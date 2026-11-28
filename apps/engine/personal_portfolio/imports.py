"""Bounded statement decoding. No formulas, external workbook resources or PDF OCR."""
import base64
import binascii
import csv
import io
import posixpath
import re
import zipfile
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from lxml import etree as xml

MAX_BYTES = 3_500_000
MAX_EXPANDED = 32_000_000
MAX_ROWS = 40_000
MAX_COLS = 100
VERSION = "groww-import/2"
FIELDS = """kind date account instrument name wrapper folio order_id fill_id quantity price amount fees taxes settlement reference status coverage funding basis published convention underlying weight asset_class sector market_cap tag frozen counterparty debit credit balance tolerance time side definition symbol exchange""".split()
TYPES = set("""buy sell executed_order order holding cash_snapshot unsettled_snapshot value_snapshot deposit withdrawal dividend interest coupon maturity fee tax split bonus transfer_in transfer_out opening opening_cash reversal mark return_level session benchmark classification disclosure factor tag strategy_definition reference""".split())
ALIASES = {
    'date': ['trade date','transaction date','allotment date','execution date and time','as of'],
    'instrument':['isin','scheme code','scheme identifier','amfi code','index name','indexname'],
    'quantity':['units','shares','qty'], 'price':['nav','close','closing price','execution price','net asset value','total returns index'],
    'name':['stock name','scheme name','scheme name (plan/option)'],
    'amount':['value','gross amount','closing value','current value'],
    'order_id':['exchange order id','order id'], 'fill_id':['trade id','execution id'],
    'folio':['folio no','folio number'], 'kind':['transaction type','type'],
    'settlement':['settlement date','posting date'],'reference':['voucher no','ref'],
    'status':['order status'], 'debit':['debit rs'], 'credit':['credit rs'],'balance':['balance rs'],
    'basis':['buy value','invested value'],'published':['publication time'],
}
PROFILES = ['mapped','groww_stock_orders','groww_balance','groww_stock_holdings','groww_fund_orders','groww_fund_holdings','pnl_reference','amfi_nav','nifty_tri','contract_note','cas','transcribed']
def norm(v):
    return ' '.join(re.findall(r'[a-z0-9]+', str(v).lower()))

def number(v):
    try:
        d = Decimal(str(v).replace(',', '').replace('₹','').strip())
    except (ValueError, InvalidOperation):
        raise ValueError('Invalid decimal quantity or amount') from None
    if not d.is_finite() or abs(d) >= 10**18 or d.as_tuple().exponent < -18:
        raise ValueError('Decimal outside supported precision')
    return d

def day(v):
    for fmt in ('%Y-%m-%d','%d-%m-%Y','%d/%m/%Y','%d %b %Y','%d-%b-%Y','%d-%m-%Y %I:%M %p','%Y-%m-%d %H:%M:%S','%d-%m-%Y %H:%M:%S'):
        try:
            return datetime.strptime(str(v).strip(),fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError('Supply an Indian business date, preferably YYYY-MM-DD')

def decode(data):
    if len(data)>4*((MAX_BYTES+2)//3):
        raise ValueError('Upload exceeds 3.5 MB. Split the source by period.')
    try:
        raw=base64.b64decode(data, validate=True)
    except (ValueError,binascii.Error):
        raise ValueError('Invalid base64 upload') from None
    if not 0<len(raw)<=MAX_BYTES:
        raise ValueError('Choose a non-empty file up to 3.5 MB')
    return raw

def xmlpart(z, name):
    raw = z.read(name)
    if b'<!DOCTYPE' in raw or b'<!ENTITY' in raw:
        raise ValueError('Unsupported workbook XML declarations')
    return xml.fromstring(raw, xml.XMLParser(resolve_entities=False,no_network=True,huge_tree=False))

def xlsx(raw, select):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        members=z.infolist()
        if len(members)>1024 or sum(m.file_size for m in members)>MAX_EXPANDED or any(m.flag_bits&1 for m in members):
            raise ValueError('Workbook exceeds expansion limits or is encrypted. Export one sheet as CSV.')
        if len({m.filename for m in members})!=len(members):
            raise ValueError('Workbook contains duplicate parts')
        wb=xmlpart(z,'xl/workbook.xml')
        rel={r.get('Id'):r.get('Target') for r in xmlpart(z,'xl/_rels/workbook.xml.rels') if r.get('TargetMode')!='External'}
        sheets={s.get('name'):rel[s.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')] for s in wb.findall('.//{*}sheet')}
        selected=select or next(iter(sheets))
        if selected not in sheets:
            raise ValueError('Select an available worksheet')
        path=posixpath.normpath(posixpath.join('xl',sheets[selected])).lstrip('/')
        if not path.startswith('xl/worksheets/'):
            raise ValueError('Unsupported worksheet relationship')
        strings=[''.join(t.text or '' for t in s.iterfind('.//{*}t')) for s in xmlpart(z,'xl/sharedStrings.xml')] if 'xl/sharedStrings.xml' in z.namelist() else []
        date_styles=set()
        if 'xl/styles.xml' in z.namelist():
            styles=xmlpart(z,'xl/styles.xml')
            fmts={int(f.get('numFmtId')):f.get('formatCode','') for f in styles.findall('.//{*}numFmt')}
            for i,x in enumerate(styles.findall('{*}cellXfs/{*}xf')):
                fid=int(x.get('numFmtId','0'))
                if 14<=fid<=22 or re.search('[yd]',re.sub(r'"[^"]*"|\\.', '',fmts.get(fid,'')),re.I):
                    date_styles.add(i)
        origin=date(1904,1,1) if wb.find('{*}workbookPr') is not None and wb.find('{*}workbookPr').get('date1904') in ('1','true') else date(1899,12,30)
        rows=[]
        for row in xmlpart(z,path).iterfind('.//{*}sheetData/{*}row'):
            n=int(row.get('r',len(rows)+1))
            if not len(rows)<n<=MAX_ROWS:
                raise ValueError('Worksheet exceeds row limits or has invalid row numbers')
            vals=[]
            for cell in row.findall('{*}c'):
                col=0
                for c in re.match('[A-Z]+',cell.get('r','A')).group(): col=col*26+ord(c)-64
                if not len(vals)<col<=MAX_COLS: raise ValueError('Unsupported worksheet width')
                v=cell.findtext('{*}v','')
                kind=cell.get('t')
                if cell.find('{*}f') is not None: v='#FORMULA'
                elif kind=='s': v=strings[int(v)]
                elif kind=='inlineStr': v=''.join(t.text or '' for t in cell.iterfind('.//{*}t'))
                elif kind=='n' or kind is None:
                    if v and int(cell.get('s','0')) in date_styles: v=(origin+timedelta(days=int(float(v)))).isoformat()
                vals.extend(['']*(col-len(vals)-1)+[v])
            rows.extend([[]]*(n-len(rows)-1)+[vals])
        return list(sheets),selected,rows

def table(raw, sheet=''):
    try:
        if raw.startswith(b'PK'):
            return xlsx(raw,sheet)
        txt=raw.decode('utf-8-sig')
        first=next((l for l in txt.splitlines() if ',' in l or ';' in l or '\t' in l),'')
        delim=max((',', ';','\t'),key=first.count)
        rows=[]
        for row in csv.reader(io.StringIO(txt),delimiter=delim,strict=True):
            if len(row)>MAX_COLS or len(rows)>=MAX_ROWS: raise ValueError('CSV exceeds row or column limits')
            rows.append(row)
        return ['CSV'],'CSV',rows
    except (zipfile.BadZipFile, KeyError, IndexError, xml.XMLSyntaxError, csv.Error, UnicodeDecodeError, StopIteration, AttributeError,OverflowError):
        raise ValueError('Unreadable file. Supply UTF-8 CSV or a standard XLSX worksheet.') from None

def columns(header):
    names=[norm(h) for h in header]
    return {f:header[next(i for i,n in enumerate(names) if n in keys)] for f in FIELDS if (keys:=[norm(f),*ALIASES.get(f,[])]) and any(n in keys for n in names)}

def profile(header):
    h=set(map(norm,header))
    if 'total returns index' in h and ('index name' in h or 'indexname' in h): return 'nifty_tri'
    for name,signature in [('pnl_reference',{'buy date','sell date'}),('pnl_reference',{'realised p l'}),('groww_balance',{'balance rs','voucher no'}),('groww_stock_orders',{'exchange order id','order status'}),('groww_fund_holdings',{'scheme name','current value'}),('groww_stock_holdings',{'closing value','average buy price'}),('groww_fund_orders',{'scheme name','units','transaction type','nav'}),('amfi_nav',{'scheme code','net asset value'})]:
        if signature<=h: return name
    return 'mapped'

def inspect(raw,sheet='',header=0):
    sheets,selected,rows=table(raw,sheet)
    if not header:
        header=max(range(min(100,len(rows))),key=lambda i:len(columns(rows[i]))+(10 if profile(rows[i])!='mapped' else 0),default=0)+1
    if not 1<=header<=len(rows): raise ValueError('Select a header row within the worksheet')
    headers=[str(c).strip() for c in rows[header-1]]
    return {'sheets':sheets,'sheet':selected,'header':header,'columns':headers,'mapping':columns(headers),'profile':profile(headers),'fields':FIELDS,'profiles':PROFILES},rows[header:]

class Deferred(ValueError):
    pass

def normalize(row, p, opts):
    r={k:str(v).strip() for k,v in row.items() if str(v).strip()}
    r['account']=r.get('account') or opts.get('account') or 'Groww'
    r['date']=r.get('date') or ('' if p in ('groww_stock_orders','groww_balance','groww_fund_orders','cas','contract_note') else opts.get('date',''))
    k=norm(r.get('kind','')).replace(' ','_')
    if k in ('charge_summary','charges_summary','settlement','settlement_bill','contract_total'):
        r['status']='Corroborating settlement or aggregate charge total'
        k='reference'
    if p=='pnl_reference': return {'kind':'reference','account':r['account'],'date':opts.get('date',''),'status':'P&L summary retained for independent review'}
    if p=='groww_balance':
        debit,credit=number(r.get('debit',0)),number(r.get('credit',0))
        r['amount']=str(abs(credit-debit))
        if k in ('deposit','withdrawal','fee','tax','interest','dividend','reference'): pass
        elif k in ('receipt','reciept') and credit>0 and not debit: k='deposit'
        elif k=='payment' and debit>0 and not credit: k='withdrawal'
        elif k=='bill': k='reference'
        else: raise Deferred('Classify this journal voucher from independent payment or charge evidence')
        r['status']='Balance posting; settlement bills are comparison evidence'
    if p=='groww_stock_orders':
        if r.get('status','').lower()=='executed' and k in ('buy','sell'):
            r['side']=k
            k='executed_order'
        else: k='order'
        r['wrapper']=r.get('wrapper') or opts.get('wrapper') or 'listed'
    if p in ('cas','groww_fund_orders'):
        k={'sip':'buy','sip_allotment':'buy','purchase':'buy','allotment':'buy','redemption':'sell','redeem':'sell'}.get(k,k)
        r['wrapper']='fund'
        r['funding']=r.get('funding') or opts.get('funding','')
        if r['funding'] not in ('bank','broker'): raise Deferred('Confirm bank or broker funding for the fund transactions')
    if p in ('groww_stock_holdings','groww_fund_holdings'):
        k='holding'
        r['wrapper']='fund' if p=='groww_fund_holdings' else 'listed'
        r['coverage']=r['wrapper']
    if p=='amfi_nav':
        k='mark'
        r['wrapper']='fund'
    if p=='nifty_tri':
        k='benchmark'
        r['convention']='TRI'
        r['instrument']=r.get('instrument','').strip().upper()
        if r['instrument'] and not r['instrument'].endswith(' TRI'): r['instrument']+=' TRI'
    if k not in TYPES: raise Deferred('Map a supported economic event or reference type')
    r['kind']=k
    if p=='groww_stock_orders' and ' ' in r['date']:
        try: r['time']=datetime.strptime(r['date'],'%d-%m-%Y %I:%M %p').strftime('%H:%M:%S')
        except ValueError: pass
    r['date']=day(r['date'])
    if r.get('settlement') and r['settlement'].upper() not in ('NA','N/A','-'):
        r['settlement']=day(r['settlement'])
        if k in ('buy','sell','executed_order') and r['settlement']<r['date']: raise ValueError('Settlement precedes execution')
    else: r.pop('settlement',None)
    if r.get('published'):
        from india.calendar import IST
        try:
            dt=datetime.fromisoformat(r['published'])
            if dt.tzinfo is None: dt=dt.replace(tzinfo=IST)
            r['published']=dt.astimezone(IST).isoformat()
        except ValueError: raise ValueError('Invalid source publication timestamp') from None
    if r.get('frozen'): r['frozen']=day(r['frozen'])
    for f in ('quantity','amount','price','fees','taxes','basis','weight','balance','tolerance'):
        if f in r:
            n=number(r[f])
            if n<0 and f not in ('balance','weight') and k not in ('cash_snapshot','unsettled_snapshot','opening_cash','factor'): raise ValueError('Unexpected negative '+f)
            r[f]=format(n,'f')
    needs_instrument=k in ('buy','sell','executed_order','opening','holding','split','bonus','mark','return_level','benchmark','classification','disclosure','tag','factor') or (k in ('transfer_in','transfer_out') and 'quantity' in r)
    if needs_instrument and not r.get('instrument'):
        if r.get('wrapper')=='fund' and re.search(r'\b(direct|regular)\b',r.get('name',''),re.I) and re.search('growth|idcw|dividend',r['name'],re.I):
            r['instrument']='scheme:'+norm(r['name'])
        else: raise Deferred('Resolve exact instrument, including fund plan and option')
    if k in ('buy','sell','executed_order','split','bonus','opening','holding') or (k.startswith('transfer_') and r.get('instrument')):
        if 'quantity' not in r or number(r['quantity'])<0 or (k!='holding' and not number(r['quantity'])): raise ValueError('Missing or invalid units')
    if k=='executed_order' and r.get('side') not in ('buy','sell'): raise ValueError('Executed order needs a buy or sell side')
    if k=='tag' and not r.get('tag'): raise ValueError('Specify a strategy tag')
    if k=='strategy_definition' and not all(r.get(f) for f in ('tag','definition','reference')): raise ValueError('Supply a strategy name, immutable definition and version reference')
    if k=='tag' and r.get('frozen') and not r.get('reference'): raise Deferred('Link the frozen assignment to its strategy definition reference')
    if k=='factor' and 'amount' not in r: raise ValueError('Specify the dated proxy return as a decimal amount')
    if k in ('buy','sell','executed_order','mark','return_level','benchmark'):
        if not r.get('price') and r.get('amount') and number(r.get('quantity',0))>0:
            r['price']=format((number(r['amount'])/number(r['quantity'])).quantize(Decimal('0.000000000001')),'f')
        if number(r.get('price',0))<=0: raise ValueError('A positive mark or execution price is required')
    if k in ('buy','sell','executed_order'):
        sign=1 if (r.get('side') or k)=='sell' else -1
        gross=number(r['amount']) if 'amount' in r else number(r['quantity'])*number(r['price'])
        r['amount']=format(gross,'f')
        r['net_amount']=format(sign*gross-number(r.get('fees',0))-number(r.get('taxes',0)),'f')
    if r.get('time'):
        try:
            from india.calendar import IST
            from datetime import timezone
            stamp=datetime.fromisoformat(r['date']+'T'+r['time'])
            if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=IST)
            r['timestamp_utc']=stamp.astimezone(timezone.utc).isoformat()
        except ValueError: raise ValueError('Invalid execution time') from None
    if k in ('deposit','withdrawal','dividend','interest','coupon','maturity','fee','tax','cash_snapshot','unsettled_snapshot','value_snapshot','opening_cash') or (k.startswith('transfer_') and not r.get('instrument')):
        if 'amount' not in r: raise ValueError('Missing amount')
    if k=='reversal' and not r.get('reference'): raise ValueError('Supply the event ID to reverse')
    if k=='split' and number(r['quantity'])<=0: raise ValueError('Split ratio must be positive')
    if k=='mark' and r.get('convention','raw') not in ('raw','nav'): raise Deferred('Import unadjusted closes or published NAV for unit accounting')
    if k=='benchmark' and r.get('convention') not in ('TRI','price','policy'): raise Deferred('Identify verified total return (TRI), price return, or documented policy level')
    if k=='disclosure' and (not r.get('underlying') or not 0<=number(r.get('weight',-1))<=1): raise ValueError('Supply underlying and a fractional weight')
    if k.startswith('transfer_') and not r.get('counterparty'): raise Deferred('Identify the covered counterparty account; use withdrawal/deposit for external cash')
    return r
