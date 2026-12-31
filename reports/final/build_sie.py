"""Render the editable report and defense deck from the local, anonymised results."""
from pathlib import Path
from html import escape
import csv
from markdown_it import MarkdownIt
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

base=Path(__file__).resolve().parent
md=MarkdownIt("commonmark",{"breaks":True}).enable("table")
pages=(base/"RAPPORT_MINIPROJET_MOOCCUBEX.md").read_text(encoding="utf8").split("\n---\n")
rows=list(csv.DictReader((base/"sie_test.csv").open(encoding="utf8")))
css="""
@page{size:A4;margin:0}
*{box-sizing:border-box}body{margin:0;background:#eef2f4;color:#162e44;font:11.6pt/1.44 'Segoe UI',Arial}
section{margin:auto;background:white;position:relative;width:210mm;height:297mm;padding:18mm 17mm 20mm;break-after:page}
header,footer{font:bold 9pt Arial;letter-spacing:1.5px;color:#007765;display:flex;justify-content:space-between}
header{padding-bottom:4mm;border-bottom:1px solid #b6dcd7;margin-bottom:9mm}
footer{position:absolute;bottom:10mm;left:17mm;right:17mm}
h1{font: bold 26pt/1.12 Georgia;margin:0 0 6mm;letter-spacing:-.6px}
h2{font:bold 14pt/1.15 Arial;color:#007765;margin:5mm 0 2mm}
p{margin:2mm 0 3mm}table{width:100%;border-collapse:collapse;font-size:9.5pt;line-height:1.3}
th,td{padding:1.65mm;border-bottom:1px solid #c8dfdd}th{background:#14344d;color:white;text-align:left}tr:nth-child(even){background:#eff7f6}
td:first-child{font-weight:600;min-width:29mm}
blockquote{margin:4mm 0;padding:1.5mm 4mm;border-left:3px solid #0ba797;background:#e4f5f1;font-weight:600}
blockquote p{margin:1mm 0}img{width:100%;border:1px solid #cad7db}
section:first-of-type{background:#102c43;color:white}section:first-of-type h1{font-size:39pt;margin-top:33mm}
section:first-of-type h2,section:first-of-type header,section:first-of-type footer{color:#68e2cc}
section:first-of-type blockquote{background:#18405b;margin:12mm 0}
section:nth-child(6) table{font:9pt Arial}
a{color:#006c61}section:first-of-type a{color:#68e2cc}
section:nth-child(14) td:not(:first-child){text-align:right;font-variant-numeric:tabular-nums}
section:nth-child(14) td:nth-child(3){font-weight:bold;color:#005d54}
section:nth-child(14) tbody tr:first-child{background:#d3f4e9}
section:last-child{break-after:auto}
article a{text-decoration-thickness:1px;text-underline-offset:3px}
"""
html='<meta charset="utf-8"><style>'+css+'</style>'
for i,page in enumerate(pages,1):
    rendered=md.render(page.strip())
    if i==14:
        from re import sub
        def bar(match):
            value=float(match[1].replace(",","."))
            return f'<td style="background:linear-gradient(90deg,#a4e1d5 {100*value/.08:.2f}%,transparent 0)">{match[1]}</td>'
        rendered=sub(r"(?<=</td>\n)<td>(0,\d{4})</td>(?=\n<td>\d+,\d+%)",bar,rendered)
    if i==6:
        # Make ranking differences visible without changing the reported values.
        for row in rows:
            value=float(row["nDCG@10"])
            formatted=f"{value:.4f}".replace(".",",")
            rendered=rendered.replace(">"+formatted+"</td>",f'><span style="display:block;background:linear-gradient(90deg,#9fdfcb {100*value/.08:.1f}%,transparent 0)">' +formatted+"</span></td>")
    html+=f'<section><header><span>ENS MEKNÈS / MASTER SIE</span><span>RECOMMANDATION ÉDUCATIVE</span></header><article>'+rendered+f'</article><footer><span>MOOCCubeX   ·   2026 / 27</span><span>{i:02} / {len(pages)}</span></footer></section>'
file=base/"Rapport_SIE.html"
file.write_text(html,encoding="utf8")
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="chrome")
    page=browser.new_page()
    page.goto(file.as_uri())
    page.emulate_media(media="print")
    print(page.evaluate("""()=>Array.from(document.querySelectorAll('article'),a=>{
        let f=parseFloat(getComputedStyle(a).fontSize);
        const over=()=>a.getBoundingClientRect().bottom>a.parentElement.getBoundingClientRect().bottom-76;
        while(over()&&f>11){a.style.fontSize=(f-=.3)+'px';a.style.lineHeight='1.32';}
        if(over()||a.scrollWidth>a.clientWidth+1)throw Error(a.innerText.slice(0,25));
        return Math.round(f*10)/10;
    })"""))
    pdf=base/"Rapport_SIE.pdf"
    page.pdf(path=str(pdf),prefer_css_page_size=True,print_background=True)
    browser.close()
assert len(PdfReader(pdf).pages)==len(pages)
print("pages",len(pages))
