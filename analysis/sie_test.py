"""Audit temporel local, sans accès à la base applicative."""
import os
os.environ["OPENBLAS_NUM_THREADS"] = "2"
import time
from pathlib import Path
import numpy as np
import pandas as pd
import torch
from scipy import sparse
from sklearn.preprocessing import normalize
import faiss

torch.set_num_threads(2)
faiss.omp_set_num_threads(1)
torch.manual_seed(42)
rng = np.random.default_rng(42)
root = Path(__file__).resolve().parents[1]
data = root / "data/processed"
out = root / "reports/final"
courses = sorted(np.load(root/"deployment/catalog.npz")["courses"].tolist())
idx = {c:i for i,c in enumerate(courses)}
n = len(idx)
test = pd.read_csv(data/"test.csv").set_index("user_id")
val = pd.read_csv(data/"validation.csv").set_index("user_id")
train = pd.read_csv(data/"train.csv")
for frame in (train,val,test):
    frame["enroll_time"]=pd.to_datetime(frame.enroll_time,format="mixed",utc=True)
last = train.groupby("user_id").enroll_time.max()
valid = (last < val.enroll_time.reindex(last.index)) & (val.enroll_time.reindex(last.index) < test.enroll_time.reindex(last.index))
print("strict",valid.sum(),len(last))
users = last.index
matrix = sparse.csr_matrix((np.ones(len(train),dtype="f"),(users.get_indexer(train.user_id),
    train.course_id.map(idx))),shape=(len(users),n))
del train
matrix.data.fill(1)
sample = test.loc[valid[valid].index]
sample = sample[sample.course_id.isin(idx)].sample(512,random_state=42)
u = users.get_indexer(sample.index)
seen = matrix[u].toarray()>0
v = val.loc[sample.index].course_id.map(idx).fillna(-1).astype(int).values
seen[np.where(v>=0)[0],v[v>=0]]=True
target = sample.course_id.map(idx).values
ok = ~seen[np.arange(len(u)),target]
u,target,seen = u[ok],target[ok],seen[ok]
print("retained",len(u))
pop = np.asarray(matrix.sum(0)).ravel()
mapping = pd.read_csv(data/"course_mapping_hybrid.csv").set_index("course_id")
tf = normalize(sparse.load_npz(data/"course_tfidf.npz").tocsr()[mapping.loc[courses,"idx"].values].astype("f"))
content = (normalize(matrix[u] @ tf) @ tf.T).toarray()
item = normalize(matrix.T.tocsr())
sim = (item @ item.T).toarray()
np.fill_diagonal(sim,0)
sim[sim<np.partition(sim,-50,axis=1)[:, -50,None]]=0
knn = matrix[u] @ sim
del item,sim

def checkpoint(name):
    # Local trusted training checkpoints only.
    model=torch.load(root/"models"/(name+".pth"),map_location="cpu",weights_only=False)
    w=model["model_state_dict"]
    rows=[model["user_to_idx"][k] for k in users[u]]
    cols=[model["course_to_idx"][k] for k in courses]
    x=w["user_embedding.weight"][rows]
    y=w["course_embedding.weight"][cols]
    if name=="matrix_factorization":
        return (x@y.T+w["course_bias.weight"][cols].T).numpy()
    def mlp(z,key):
        def layer(t,i):
            k=key+"."+str(i)
            return t@w[k+".weight"].T+w[k+".bias"]
        return torch.nn.functional.normalize(layer(layer(z,0).relu(),2))
    if name=="two_tower_model":
        x,y=mlp(x,"user_tower"),mlp(y,"course_tower")
        np.savez_compressed(root/"deployment/tower.npz", courses=np.array(courses), vectors=y.numpy())
        flat=faiss.IndexFlatIP(y.shape[1])
        ann=faiss.IndexHNSWFlat(y.shape[1],24,faiss.METRIC_INNER_PRODUCT)
        ann.hnsw.efSearch=80
        for index in (flat,ann):
            index.add(y.numpy())
        ref=flat.search(x.numpy(),10)[1]
        times=[]
        results=[]
        for q in x.numpy():
            t=time.perf_counter()
            results.append(ann.search(q[None],10)[1][0])
            times.append((time.perf_counter()-t)*1000)
        print("HNSW p50,p95,recall10",np.percentile(times,[50,95]),np.mean([len(set(a)&set(b))/10 for a,b in zip(ref,results)]))
    else:
        x=mlp(x,"user_mlp")
        y=torch.tensor(np.load(root/"models/course_embeddings_hybrid.npy")[cols])
    print(name,"mean cosine",float((y.sum(0).square().sum()-n)/(n*(n-1))))
    return (x@y.T).numpy()

mf=checkpoint("matrix_factorization")
tower=checkpoint("two_tower_model")
hybrid=checkpoint("two_tower_hybrid")

# Train-only NCF probe for the evaluated profiles. No reuse of notebook 08 random split.
pos,course=matrix[u].nonzero()
net=torch.nn.Sequential(torch.nn.Linear(48,32),torch.nn.ReLU(),torch.nn.Linear(32,1))
ue,ce=torch.nn.Embedding(len(u),16),torch.nn.Embedding(n,16)
optimizer=torch.optim.Adam(list(ue.parameters())+list(ce.parameters())+list(net.parameters()),lr=.005)
def score(a,b):
    x,y=ue(torch.as_tensor(a).long()),ce(torch.as_tensor(b).long())
    return net(torch.cat([x,y,x*y],1)).flatten()
history=matrix[u].toarray()
for epoch in range(6):
    for batch in np.array_split(rng.permutation(len(pos)),max(1,len(pos)//512)):
        a,b=pos[batch],course[batch]
        neg=rng.integers(n,size=len(a))
        while (mask:=history[a,neg]>0).any():
            neg[mask]=rng.integers(n,size=mask.sum())
        loss=torch.nn.functional.softplus(score(a,neg)-score(a,b)).mean()
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
with torch.no_grad():
    ncf=np.stack([score(torch.full((n,),i),torch.arange(n)).numpy() for i in range(len(u))])

def scale(a):
    return (a-a.min(1,keepdims=True))/(np.ptp(a,axis=1,keepdims=True)+1e-8)
m,c,k=map(scale,[mf,content,knn])
blend=.7*k+.1*m+.2*c
rows=[]
def evaluate(name,s,weight=1):
    start=time.perf_counter()
    order=np.argsort(-np.where(seen,-np.inf,s),axis=1)[:,:50 if weight<1 else 20]
    if weight<1:
        for i,pool in enumerate(order):
            values=scale(s[i,pool][None])[0]
            similarities=(tf[pool]@tf[pool].T).toarray()
            selected=[]
            redundancy=np.zeros(len(pool))
            for _ in range(20):
                j=np.argmax(weight*values-(1-weight)*redundancy)
                selected.append(j)
                values[j]=-np.inf
                redundancy=np.maximum(redundancy,similarities[j])
            order[i,:20]=pool[selected]
    elapsed=1000*(time.perf_counter()-start)/len(u)
    row=dict(model=name,users=len(u),ranking_ms=elapsed)
    for cutoff in [5,10,20]:
        matches=(order[:,:cutoff]==target[:,None])
        hits=matches.any(1)
        rank=1+matches.argmax(1)
        for label,metric in dict(P=hits/cutoff,R=hits,HR=hits,MRR=hits/rank,nDCG=hits/np.log2(rank+1)).items():
            row[f"{label}@{cutoff}"]=metric.mean()
    top=order[:,:10]
    row["Coverage"]=len(np.unique(top))/n
    row["Novelty"]=float(-np.log2(pop[top]/pop.sum()).mean())
    row["ILD"]=np.mean([1-(tf[r]@tf[r].T).toarray()[np.triu_indices(10,1)].mean() for r in top])
    rows.append(row)
for name,s in [("Popularité",np.broadcast_to(pop,m.shape)),("Item-KNN",knn),("MF",mf),("TF-IDF",content),("NCF sonde",ncf),("Two-Tower",tower),("Two-Tower hybride",hybrid),("MF + contenu",.5*m+.5*c),("KNN + contenu",.7*k+.3*c),("Fusion",blend)]:
    evaluate(name,s)
evaluate("Fusion + MMR",blend,.7)
evaluate("MF + contenu + MMR",.5*m+.5*c,.8)
df=pd.DataFrame(rows)
print(df[["model","nDCG@10","ILD","Coverage"]])
df.to_csv(out/"sie_test.csv",index=False)
