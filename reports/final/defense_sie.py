"""Create the editable 14-slide defense deck and the speaker outline."""
import csv
from pathlib import Path
from pptx import Presentation
from pptx.util import Inches,Pt
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE

base=Path(__file__).resolve().parent
deck=Presentation()
deck.slide_width=Inches(13.333)
deck.slide_height=Inches(7.5)
ink,green,mint,paper,gray="102D44","007567","67DFCA","F5F8F7","506B79"
def box(x,y,w,h,color):
    a=slide.shapes.add_shape(MSO_SHAPE.RECTANGLE,Inches(x),Inches(y),Inches(w),Inches(h))
    a.fill.solid()
    a.fill.fore_color.rgb=RGBColor.from_string(color)
    a.line.fill.background()
def txt(x,y,w,h,t,n,color,bold=False):
    a=slide.shapes.add_textbox(Inches(x),Inches(y),Inches(w),Inches(h))
    f=a.text_frame
    f.word_wrap=True
    f.margin_left=f.margin_right=f.margin_top=f.margin_bottom=0
    p=f.paragraphs[0]
    p.text=t
    p.font.name="Calibri"
    p.font.size=Pt(n)
    p.font.bold=bold
    p.font.color.rgb=RGBColor.from_string(color)

# 300 seconds per speaker
slides=[
("Choisir un cours avec peu de traces","MOOCCubeX","Master 2 SIE · ENS de Meknès|Piste 2 · Recherche vectorielle et hybridation|Encadrement · Pr. Abdelaaziz Hessane",30,
"Partons du cas d’un étudiant qui vient de rejoindre le master. Il choisit trois thèmes et veut comprendre pourquoi un cours lui est proposé. Nous examinons comment retrouver des cours utiles, diversifier puis recueillir une appréciation."),
("Un clic est un signal ambigu","Question de recherche","Intérêt ou difficulté ?|Comment personnaliser le premier écran sans historique ?|Comment laisser une note après la consultation ?",40,
"Un retour fréquent peut refléter une difficulté. Présenter le problème du choix, les langues des supports et les contraintes des deux cohortes. Distinguer la prédiction d’une inscription de la satisfaction et de l’acquisition de connaissances."),
("Un catalogue dense en cours, peu de traces par profil","MOOCCubeX · analyse exploratoire","373 320 profils dans le train|6 723 381 inscriptions et 3 003 cours|99,40 % de cellules non observées",45,
"Le noyau filtré retient les utilisateurs ayant au moins cinq cours. Une case vide peut simplement indiquer qu’un cours n’a pas été proposé. L’échantillon favorise donc les étudiants actifs. Les données du master restent séparées."),
("Comparer les modèles sur le même choix","Protocole temporel","Dernier choix réservé au test|10 000 profils historiques par partition|Train et validation exclus des candidats",45,
"NCF et les deux tours ont été réentraînés uniquement sur les inscriptions du train. La quatrième époque est retenue sur validation. Le filtrage initial favorise les profils actifs. Des dates égales sont possibles."),
("Deux tours, un espace de recherche","Piste 2 · FAISS","Tour utilisateur et tour cours · 64 dimensions|HNSW contre Flat · rappel@10 de 1,000|P95 de recherche seule · 0,085 ms",50,
"Les tours encodent les utilisateurs connus et les cours séparément. Expliquer le produit scalaire normalisé et l’index HNSW. Le rappel des voisins compare deux algorithmes de recherche. Il ne mesure pas le classement pédagogique. En service, un nouvel inscrit utilise ses thèmes puis un barycentre des cours appréciés."),
("Du profil à une liste diversifiée","Architecture hybride","Démarrage à froid → thèmes ou popularité|Scores MF + TF-IDF → pondération|MMR → compromis pertinence et redondance",45,
"Décrire les quatre patrons : Switching pour les thèmes, Weighted pour le score, Cascade pour le reclassement, Feature Combination dans la tour expérimentale. La recherche ANN limite les candidats après retour positif. Un mode exact permet la comparaison."),
("MF + TF-IDF arrive en tête","Test temporel · 10 000 profils · nDCG@10","chart",45,
"Sur 10 000 profils historiques, MF + TF-IDF à poids égaux arrive en tête des sept modèles avec un nDCG@10 de 0,0651 et un rappel@10 de 11,76 %. Le Two-Tower hybride réentraîné atteint 0,0486 et couvre 66,67 % du catalogue, contre 44,72 % pour MF + TF-IDF. Le moteur en service reste inchangé. L’écart de nDCG du modèle hybride à deux tours est de −0,0165, avec un intervalle apparié à 95 % de −0,0208 à −0,0123."),
("La diversité a un coût mesurable","Étude distincte · 512 profils · mélange triple","λ = 0,7 sur 50 candidats|ILD de 0,917 à 0,949|nDCG@10 de 0,0742 à 0,0687",45,
"Montrer comment la pénalité de similarité modifie l’ordre de la liste. À λ égal à un, la pertinence domine. Comparer au modèle MF plus contenu pour lequel l’indicateur de classement progresse légèrement. Un réglage unique ne garantit pas le meilleur compromis."),
("Le parcours continue après le clic","Interface étudiante","fiche_test.png",40,
"Sur la capture locale, le cours quitte le Top 10 puis reste dans l’historique. Le chronomètre s’interrompt en cas d’inactivité. L’étudiant peut terminer puis noter et modifier son commentaire. Le quiz autonome n’évalue pas la compréhension d’une ressource externe."),
("Séparer service et entraînement","Architecture de déploiement","Render · Streamlit → FastAPI privée|Supabase · profils, sessions et actions|ETL → candidat validé → activation contrôlée",45,
"Présenter le schéma mooccubex et le mode local SQLite. La base hébergée survit au cycle de vie du service. L’ETL est relançable. Le contrôle à 4 096 positifs n’a pas amélioré le score. Simuler un retour arrière sans changer le service public."),
("Du suivi technique au suivi pédagogique","Dashboard administrateur","admin_test.png",45,
"Capture de scénario isolé. Expliquer la distinction entre exposition et interaction, le filtre TN/TA, les onglets de dérive et le choix de fréquence. Le P95 PostgreSQL local est de 75,1 ms sans cache sur 25 appels. SQLite dépasse la cible sur cette série."),
("La campagne reste à mesurer","Expérimentation en ligne","A · Popularité     /     B · Hybride|Unité statistique · étudiant évaluateur|Objectif · 20–30 étudiants et 150–250 actions",45,
"Présenter la répartition équilibrée par cohorte, la moyenne par personne, Welch, la p-value, le d de Cohen et l’intervalle à 95 %. Les traces historiques incomplètes ne permettent pas de reconstruire le terrain. Aucun gain en ligne n’est annoncé."),
("Documenter les biais et les droits","Éthique · loi 09-08","Écart TN − TA de complétion déclarée|Langue du titre et exposition par domaine|Consentement, effacement et accès restreint",40,
"Les effectifs et labels conditionnent les conclusions sur l’équité. Les titres traduits ne changent pas la langue du contenu. Expliquer les limites des pseudonymes, les formalités institutionnelles et les transferts. Montrer la carte du modèle."),
("Quelles preuves avant généralisation ?","Conclusion et démonstration","Comparer la cascade à la voie exacte|Mesurer les cohortes et la latence distante|Démo · parcours, dashboard, λ et ETL",40,
"Retenir la compétitivité du voisinage et la rapidité de recherche locale. Annoncer les limites de la révision. Passer à cinq minutes de démonstration puis cinq minutes de questions. Ne déclencher aucune opération de production.")
]
guide=["# Soutenance · 20 minutes","Intervenant 1 · diapositives 1 à 7. Intervenant 2 · diapositives 8 à 14."]
assert sum(x[3] for x in slides[:7])==sum(x[3] for x in slides[7:])==300
model_names={'mf_tfidf_0_5': 'MF + TF-IDF (50/50)', 'two_tower': 'Two-Tower ID', 'hybrid': 'Two-Tower hybride', 'ncf': 'NCF temporel', 'popularity': 'Popularité', 'mf': 'MF', 'tfidf': 'TF-IDF'}
for i,(title,tag,body,seconds,note) in enumerate(slides,1):
    slide=deck.slides.add_slide(deck.slide_layouts[6])
    dark=i in (1,8,14)
    bg,fg,accent=(ink,paper,mint) if dark else (paper,ink,green)
    box(0,0,13.333,7.5,bg)
    box(.68,.54,.32,.08,accent)
    txt(1.15,.44,11.4,.4,tag.upper(),14,accent,True)
    txt(.68,1,12.1,1.3,title,32 if len(title)>45 else 37,fg,True)
    if body=="chart":
        rows=[r for r in csv.DictReader((base.parents[1]/"data/processed/comparison_temporal.csv").open(encoding="utf8")) if r["split"]=="test"]
        for j,row in enumerate(sorted(rows,key=lambda r:-float(r["ndcg@10"]))):
            val=float(row["ndcg@10"])
            y=2.18+.61*j
            txt(.72,y,3.45,.35,model_names[row["model"].replace(".", "_")],14,ink,True)
            box(4.28,y+.045,100*val,.18,green if j==0 else "7EABB5")
            txt(11.38,y-.02,1.2,.35,f"{val:.4f}".replace(".",","),14,ink)
    elif body.endswith(".png"):
        slide.shapes.add_picture(str(base/body),Inches(.7),Inches(1.9),width=Inches(6.86))
        txt(8,2.43,4.45,.6,"TEST LOCAL",16,green,True)
        txt(8,3.07,4.55,2.8,("Consulter, terminer, noter puis corriger sa note." if i==9 else "Suivre les actions, la qualité et les dérives sans mélanger terrain et simulation."),25,ink,True)
        txt(8,5.87,4.4,.62,"Scénario isolé · compte fictif",14,gray)
    else:
        for j,line in enumerate(body.split("|")):
            y=2.48+1.21*j
            txt(.74,y+.08,1,.5,f"0{j+1}",17,accent,True)
            txt(1.59,y,10.98,.94,line,24,fg,True)
            box(.72,y+.92,11.8,.012,"37546A" if dark else "CFDFE1")
    txt(.72,6.93,11,.36,"MOOCCubeX    /    SIE    ·    Révision locale du 31 décembre 2026",12,accent)
    txt(11.55,6.92,1.2,.35,f"{i:02} / 14",12,accent,True)
    speech=f"Membre {1 if i<=7 else 2} · {seconds} secondes. "+note
    slide.notes_slide.notes_text_frame.text=speech
    guide.extend([f"## {i}. {title}",speech])
deck.save(base/"Soutenance_SIE.pptx")
(base/"Notes_orales.md").write_text("\n\n".join(guide),encoding="utf8")
assert len(Presentation(base/"Soutenance_SIE.pptx").slides)==14
