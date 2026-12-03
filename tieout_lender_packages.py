"""Tie-out check: parse every generated PDF with pdftotext and compare to generated_data parquets. Run after generate_lender_packages.py."""
import json, re, subprocess
from pathlib import Path
import pandas as pd, numpy as np
D=Path('generated_docs'); G=Path('generated_data')
fin=pd.read_parquet(G/'09_extracted_financials.parquet'); cov=pd.read_parquet(G/'10_extracted_covenants.parquet')
com=pd.read_parquet(G/'11_extracted_commentary.parquet'); cat=pd.read_parquet(G/'13_quarterly_documents.parquet'); log=pd.read_parquet(G/'12_document_ingestion_log.parquet')
txt=lambda p: subprocess.run(['pdftotext','-layout',str(p),'-'],capture_output=True,text=True).stdout
k=lambda v: f"{round(v*1000):,}" if round(v*1000)>=0 else f"({abs(round(v*1000)):,})"
errs=[]
def row(t,label):
    m=re.search(r'^\s*'+re.escape(label)+r'\s+(\(?[\d,]+\)?|[\d.]+[x%])\s*$',t,re.M); return m.group(1) if m else None
for r in fin.itertuples():
    t=txt(D/'financial_statements'/r.source_document)
    for lab,v in [('LTM net revenue',k(r.revenue_ltm)),('LTM Consolidated EBITDA',k(r.ebitda_ltm)),('Total debt (term loan plus revolver)',k(r.total_debt)),
                  ('Cash',k(r.cash)),('Net debt',k(r.net_debt)),('Total debt / LTM EBITDA',f"{r.total_debt_ebitda:.2f}x"),('LTM EBITDA / LTM interest expense',f"{r.interest_coverage:.2f}x"),
                  ('Operating cash flow / debt service',f"{r.dscr:.2f}x"),('LTM EBITDA margin',f"{r.ebitda_margin*100:.1f}%"),('Revolver availability',k(r.revolver_capacity)),('Free cash flow',k(r.free_cash_flow))]:
        if row(t,lab)!=v: errs.append((r.source_document,lab,row(t,lab),v))
    # internal: statement of ops LTM EBITDA / balance sheet balances
    ta=row(t,'Total assets'); tle=row(t,'Total liabilities and equity')
    if ta!=tle: errs.append((r.source_document,'balance',ta,tle))
    m=re.search(r'^\s*Consolidated EBITDA\s+([\d,]+)\s+\(?[\d,n/a]+\)?\s+([\d,]+)\s*$',t,re.M)
    if not m or m.group(2)!=k(r.ebitda_ltm) or m.group(1)!=k(r.ebitda_qtr): errs.append((r.source_document,'IS ebitda',m and m.groups(),(k(r.ebitda_qtr),k(r.ebitda_ltm))))
for (doc,),g in cov.groupby(['source_document']):
    t=txt(D/'compliance_certificates'/doc)
    for c in g.itertuples():
        if f"{c.tested_value:.2f}:1.00" not in t or f"{c.threshold:.2f}:1.00" not in t: errs.append((doc,c.covenant_name,'ratio missing'))
    nb=(g.compliance_status=='Breach').sum()
    nn=len(re.findall(r'[\d.]+:1\.00\s+[+-][\d.]+x \([+-][\d.]+%\)\s+No\s*$',t,re.M))
    ny=len(re.findall(r'[\d.]+:1\.00\s+[+-][\d.]+x \([+-][\d.]+%\)\s+Yes\s*$',t,re.M))
    if ny+nn!=len(g): errs.append((doc,'rows',ny+nn,len(g)))
    if nn!=nb: errs.append((doc,'breach count',nn,nb))
    if nb and 'Disclosure of Default' not in t: errs.append((doc,'no default disclosure'))
    if not nb and 'No Default or Event of Default has occurred' not in t: errs.append((doc,'missing no-default rep'))
for c in com.itertuples():
    pages=txt(D/'management_letters'/c.source_document).split('\f')
    flat=' '.join(pages[c.source_page-1].split())
    if ' '.join(c.source_text_excerpt.split()) not in flat: errs.append((c.source_document,c.theme,'excerpt not on page'))
# ltm == sum of quarters
f=fin.sort_values(['company_id','quarter_end_date'])
s=f.groupby('company_id').revenue_qtr.transform(lambda x:x.rolling(4).sum())
bad=((s-f.revenue_ltm).abs()>0.011).sum(); 
if bad: errs.append(('rolling revenue',bad))
on_disk={p.name for p in D.rglob('*.pdf')}
if set(cat.file_name)!=on_disk or not set(log.file_name)<=on_disk: errs.append(('catalog mismatch',))
old=json.load(open('borrower_names.json'))
olds=[v['old'] for k_,v in old.items() if k_.startswith('PC')]+['Segra','EQT','Oaktree','SEI','GoldenSource','Salesforce','Addepar','Seismic','Faker']
hits=[]
for p in sorted(D.rglob('*.pdf')):
    t=txt(p)
    for o in olds:
        if re.search(r'\b'+re.escape(o)+r'\b',t): hits.append((p.name,o))
    if '\u2014' in t or '\u2013' in t: hits.append((p.name,'dash'))
for df,cols in [(fin,['company_name','source_document']),(cov,['company_name','source_document','notes']),(com,['company_name','source_text_excerpt']),(cat,['company_name','file_name','volume_path']),(log,['company_name','file_name'])]:
    for c in cols:
        for o in olds[:14]:
            if df[c].astype(str).str.contains(o,regex=False).any(): hits.append((c,o))
print('errors',len(errs),errs[:10]); print('name/dash hits',len(hits),hits[:10])
print(cov.compliance_status.value_counts().to_dict(), cat.page_count.describe()[['min','max']].tolist())
