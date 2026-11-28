"""Trade-date units, settled cash and receivables. Decimal calculations until presentation."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal as D

ZERO=D(0)
def val(r,k,default=0):
    return D(str(r.get(k,default)))

def active_records(records,day):
    events=[r for r in records if r.get('date') and r['date']<=day]
    reversed_ids={r['reference'] for r in events if r['kind']=='reversal'}
    return [r for r in events if r['kind']!='reversal' and r.get('id') not in reversed_ids]

def economic(records):
    """Executed summaries provisionally supply units until comprehensive granular evidence exists."""
    groups=defaultdict(list)
    exchange_orders={(r['account'],r.get('order_id')) for r in records if r['kind']=='executed_order'}
    orders_by_day=defaultdict(list)
    for r in records:
        if r['kind']=='executed_order':orders_by_day[(r['account'],r['instrument'],r['side'],r['date'])].append(r)
    ambiguous=set()
    for r in records:
        if r['kind'] in ('buy','sell') and not r.get('order_id') and orders_by_day[(r['account'],r['instrument'],r['kind'],r['date'])]:
            matches=[o for o in orders_by_day[(r['account'],r['instrument'],r['kind'],r['date'])] if o.get('order_id')==r.get('reference') and o.get('order_id')]
            if len(matches)==1:groups[(r['account'],matches[0]['order_id'])].append(r)
            else:ambiguous.add(r['id'])
            continue
        if r['kind'] in ('buy','sell','executed_order') and r.get('order_id'):
            exchange_key=(r['account'],r.get('reference'))
            key=exchange_key if exchange_key in exchange_orders else (r['account'],r['order_id'])
            groups[key].append(r)
    skip=set(ambiguous)
    issues=['Unlinked same-session fill overlaps an executed order summary. Supply the exchange order reference.'] if ambiguous else []
    for group in groups.values():
        orders=[r for r in group if r['kind']=='executed_order']
        fills=[r for r in group if r['kind']!='executed_order']
        if not orders or not fills: continue
        o=orders[0]
        if (sum(val(r,'quantity') for r in fills)==val(o,'quantity') and
            abs(sum(val(r,'amount',val(r,'quantity')*val(r,'price')) for r in fills)-val(o,'amount',val(o,'quantity')*val(o,'price')))<=D('.02') and
            all(r['instrument']==o['instrument'] and r['kind']==o['side'] for r in fills)):
            skip.update(r['id'] for r in orders)
        else:
            skip.update(r['id'] for r in fills)
            issues.append('Partial or conflicting fill detail. Executed order total retained pending review.')
    return [r for r in records if r.get('id') not in skip],issues

class Book:
    def __init__(self):
        self.cash=defaultdict(D)
        self.pending=[]
        self.lots=defaultdict(list)
        self.averages={}
        self.names={}
        self.flows=defaultdict(D)
        self.income=self.costs=self.realised=ZERO
        self.realised_known=True
        self.opened=False
        self.issues=[]
        self.marks={}
        self.short=defaultdict(D)
        self.accounts=set()

    def settle(self,day):
        carry=[]
        for settlement,account,amount in self.pending:
            if settlement<=day: self.cash[account]+=amount
            else: carry.append((settlement,account,amount))
        self.pending=carry

    def add_lot(self,key,q,basis):
        old=sum((x[0] for x in self.lots[key]),ZERO)
        average=self.averages.get(key,ZERO)
        self.averages[key]=(average*old+basis)/(old+q) if basis is not None and average is not None else None
        self.lots[key].append([q,basis])

    def remove(self,key,q):
        acquired=[]
        while q>0 and self.lots[key]:
            lot=self.lots[key][0]
            used=min(q,lot[0])
            cost=lot[1]*used/lot[0] if lot[1] is not None else None
            acquired.append((used,cost))
            q-=used
            lot[0]-=used
            if cost is not None: lot[1]-=cost
            if not lot[0]: self.lots[key].pop(0)
        if q:
            self.short[key]+=q
            self.issues.append('Missing acquisition or opening units for '+key[1])
            acquired.append((q,None))
        if not self.lots[key]: self.averages.pop(key,None)
        return acquired

    def apply(self,r):
        k=r['kind']
        a=r['account']
        day=r['date']
        folio=r.get('folio','')
        inst=r.get('instrument','')
        key=(a,inst,folio)
        q=val(r,'quantity')
        fees=val(r,'fees')+val(r,'taxes')
        amt=val(r,'amount',q*val(r,'price'))
        movement=ZERO
        if k in ('opening','opening_cash','buy','sell','executed_order','deposit','withdrawal','dividend','interest','coupon','maturity','fee','tax','transfer_in','transfer_out'):
            self.accounts.add(a)
            if k.startswith('transfer_'): self.accounts.add(r['counterparty'])
        if inst and k in ('opening','buy','sell','executed_order','transfer_in','transfer_out'):
            prior_name,prior_wrapper=self.names.get(inst,(inst,'unspecified'))
            self.names[inst]=(r.get('name',prior_name),r.get('wrapper',prior_wrapper))
        if k=='executed_order': k=r['side']
        if k in ('buy','sell'):
            if k=='buy':
                self.add_lot(key,q,amt)
                movement=-amt-fees
            else:
                lots=self.remove(key,q)
                if any(cost is None for _,cost in lots): self.realised_known=False
                else: self.realised+=amt-sum(cost for _,cost in lots)
                movement=amt-fees
            if r.get('funding')=='bank':
                self.flows[day]-=movement
                movement=ZERO
            elif r.get('funding')=='posted':
                movement=ZERO  # The linked client ledger supplies the actual bill.
            self.costs+=fees
        elif k=='broker_posting':
            movement=amt
        elif k=='reorganisation':
            successor=r['underlying']
            transferred=val(r,'weight')
            for old_key in list(self.lots):
                if old_key[:2]!=(a,inst):continue
                new_key=(a,successor,old_key[2])
                for lot in self.lots[old_key]:
                    units,basis=lot
                    moved=basis*transferred if basis is not None else None
                    self.add_lot(new_key,units*q,moved)
                    if moved is not None:lot[1]-=moved
                if transferred==1:
                    self.lots[old_key].clear()
                    self.averages.pop(old_key,None)
                elif self.averages.get(old_key) is not None:
                    self.averages[old_key]*=1-transferred
            self.names[successor]=(r['name'],'stock')
            self.marks.pop(inst,None)
            self.marks.pop(successor,None)
        elif k in ('deposit','withdrawal'):
            movement=amt*(1 if k=='deposit' else -1)
            self.flows[day]+=movement
        elif k in ('dividend','interest','coupon','maturity'):
            if k=='maturity' and q:
                costs=self.remove(key,q)
                if any(b is None for _,b in costs): self.realised_known=False
                else: self.realised+=amt-sum(b for _,b in costs)
            elif k=='maturity':
                self.issues.append('Maturity proceeds lack redeemed units and cost basis')
            else: self.income+=amt
            self.costs+=fees
            movement=amt-fees
            if r.get('funding')=='bank':
                self.flows[day]-=movement
                movement=ZERO
        elif k in ('fee','tax'):
            self.costs+=amt
            movement=-amt
        elif k=='opening_cash':
            movement=amt
            self.opened=True
        elif k=='opening':
            self.add_lot(key,q,val(r,'basis') if 'basis' in r else None)
            self.opened=True
        elif k=='split':
            for lot in self.lots[key]: lot[0]*=q
            if self.averages.get(key) is not None: self.averages[key]/=q
            self.marks.pop(inst,None)  # A pre-split close must never price post-split units.
        elif k=='bonus':
            self.add_lot(key,q,ZERO)
            self.marks.pop(inst,None)
        elif k in ('transfer_in','transfer_out'):
            src,dst=(a,r['counterparty']) if k=='transfer_out' else (r['counterparty'],a)
            if inst:
                for units,basis in self.remove((src,inst,folio),q): self.add_lot((dst,inst,folio),units,basis)
            else:
                self.cash[src]-=amt
                self.cash[dst]+=amt
        if movement:
            settlement=r.get('settlement',day)
            if settlement>day: self.pending.append((settlement,a,movement))
            else: self.cash[a]+=movement

    def snapshot(self,day):
        rows=[]
        for key in sorted(self.lots):
            a,i,f=key
            lots=self.lots[key]
            units=sum((l[0] for l in lots),ZERO)-self.short[key]
            if not units: continue
            mark=self.marks.get(i)
            price=val(mark,'price') if mark else None
            basis=sum((l[1] for l in lots),ZERO) if all(l[1] is not None for l in lots) and not self.short[key] else None
            value=price*units if price is not None else None
            name,wrapper=self.names.get(i,(i,'unspecified'))
            rows.append(dict(instrument=i,account=a,folio=f,name=name,wrapper=wrapper,units=units,basis=basis,average_cost=self.averages.get(key),
                             price=price,mark_date=mark['date'] if mark else None,published=mark.get('published') if mark else None,
                             mark_status='unpriced' if not mark else 'observed' if mark['date']==day else 'estimated from carried mark',
                             value=value,pnl=value-basis if value is not None and basis is not None else None))
        cash=sum(self.cash.values(),ZERO)
        unsettled=sum((p[2] for p in self.pending),ZERO)
        covered=sum(r['price'] is not None for r in rows)
        nav=cash+unsettled+sum(r['value'] for r in rows) if self.accounts and covered==len(rows) else None
        contrib=sum(self.flows.values(),ZERO)
        for r in rows: r['weight']=r['value']/nav if nav and r['value'] is not None else None
        return dict(date=day,accounts=sorted(self.accounts),cash=cash if self.accounts else None,unsettled=unsettled if self.accounts else None,nav=nav,contributions=contrib if self.accounts else None,flow=self.flows.get(day,ZERO),income=self.income,costs=self.costs,
                    pnl=nav-contrib if nav is not None and not self.opened and not self.issues else None,realised=self.realised if self.realised_known else None,
                    unrealised=sum((r['pnl'] for r in rows),ZERO) if all(r['pnl'] is not None for r in rows) else None,
                    invested=sum((r['basis'] for r in rows),ZERO) if all(r['basis'] is not None for r in rows) else None,
                    opening=self.opened,holdings=rows,covered=covered,stale=sum(bool(r['mark_date'] and r['mark_date']<day) for r in rows),
                    mark_count=len(rows),issues=list(dict.fromkeys(self.issues)),cash_by_account=dict(self.cash),pending_by_account={a:sum(p[2] for p in self.pending if p[1]==a) for _,a,_ in self.pending})

def availability(r):
    return max(r['date'],r.get('published','')[:10])

def _history(records,end):
    events=active_records(records,end)
    # A reversal corrects subsequent as-of balances, retaining all previously exported reports.
    revised,issues=economic(events)
    effective=defaultdict(list)
    marks=defaultdict(list)
    for idx,r in enumerate(revised):
        if r['kind']=='mark': marks[availability(r)].append(r)
        if r['kind'] in ('classification','disclosure','tag') and availability(r)<=end: effective[availability(r)]
        effective[r['date']].append((idx,r))
        if r.get('settlement') and r['settlement']<=end: effective[r['settlement']]
    dates=sorted({*effective,*marks,end})
    book=Book()
    book.issues.extend(issues)
    timeline={}
    for day in dates:
        if day>end: continue
        book.settle(day)
        def sequence(pair):
            idx,r=pair
            # Same-session source sequence matters for real fills.
            return (0 if r['kind'] in ('opening','opening_cash','split','bonus','reorganisation') else 1,r.get('time',''),idx)
        for _,r in sorted(effective[day],key=sequence): book.apply(r)
        for r in marks[day]:
            prev=book.marks.get(r['instrument'],{})
            if r['date']>=prev.get('date',''): book.marks[r['instrument']]=r
        timeline[day]=book.snapshot(day)
    return timeline

def history(records,end):
    timeline=_history(records,end)
    # Corrections take effect on their dated boundary. Earlier decisions keep the then-known book.
    cuts=sorted({r['date'] for r in records if r['kind']=='reversal' and r['date']<=end})
    for cut in reversed(cuts):
        before=(date.fromisoformat(cut)-timedelta(days=1)).isoformat()
        prior=_history(records,before)
        original_days={r.get('date') for r in records}|{r.get('settlement') for r in records}
        timeline.update({d:s for d,s in prior.items() if d in timeline or d in original_days})
    return dict(sorted(timeline.items()))

def reconciliation(records,timeline):
    rows=[]
    statements=defaultdict(list)
    def compare(r,what,expected,observed,tol,note=''):
        if r['account'] not in timeline[r['date']]['accounts']:
            expected=None
            note='Account history or an opening balance is required for this account and date'
        diff=expected-observed if expected is not None else None
        rows.append(dict(date=r['date'],instrument=r.get('instrument',''),account=r['account'],folio=r.get('folio',''),measure=what,
                         expected=expected,observed=observed,difference=diff,tolerance=tol,status='unavailable' if diff is None else 'matched' if abs(diff)<=tol else 'difference',
                         cause=note,id=r.get('id')))
    for r in records:
        s=timeline.get(r.get('date'))
        if not s: continue
        k=r['kind']
        tol=val(r,'tolerance','0.01')
        if k=='holding':
            if r.get('coverage') and r.get('batch'):
                statements[(r['batch'],r['date'],r['account'],r['coverage'])].append(r)
            positions=[p for p in s['holdings'] if p['account']==r['account'] and p['instrument']==r['instrument']]
            if r.get('folio'):
                if any(not p['folio'] for p in positions):
                    compare(r,'folio units',None,val(r,'quantity'),D('.000001'),'Orders omit folio; import detailed CAS for this folio')
                    continue
                positions=[p for p in positions if p['folio']==r['folio']]
            compare(r,'units',sum((p['units'] for p in positions),ZERO),val(r,'quantity'),val(r,'tolerance','.000001'))
            if 'amount' in r:
                current=all(p['mark_date']==r['date'] for p in positions)
                compare(r,'holding value',sum((p['value'] for p in positions),ZERO) if current else None,val(r,'amount'),tol,'' if current else 'Independent same-date mark required')
        if k in ('cash_snapshot','unsettled_snapshot'):
            expected=s['cash_by_account'] if k=='cash_snapshot' else s['pending_by_account']
            compare(r,k,expected.get(r['account'],ZERO),val(r,'amount'),tol,'Compare trade and posting dates' if s['unsettled'] else '')
        elif k=='value_snapshot':
            ps=[p for p in s['holdings'] if p['account']==r['account']]
            ok=all(p['mark_date']==r['date'] for p in ps)
            nav=s['cash_by_account'].get(r['account'],ZERO)+s['pending_by_account'].get(r['account'],ZERO)+sum((p['value'] or ZERO for p in ps),ZERO)
            compare(r,'account NAV',nav if ok else None,val(r,'amount'),tol)
    for (_,dt,account,coverage),items in statements.items():
        portfolios=timeline[dt]['holdings']
        wrappers={'listed':{'listed','stock','etf'},'equity':{'listed','stock','etf'},'fund':{'fund','mutual fund'}}.get(coverage,{coverage})
        stated={r['instrument'] for r in items}
        for p in portfolios:
            if p['account']==account and p['wrapper'] in wrappers and p['instrument'] not in stated:
                compare(dict(items[0],instrument=p['instrument'],folio=p['folio']),'units absent from statement',p['units'],ZERO,D('.000001'))
        for i in sorted(stated):
            lines=[r for r in items if r['instrument']==i]
            ps=[p for p in portfolios if p['account']==account and p['instrument']==i]
            if any(r.get('folio') for r in lines) and any(not p['folio'] for p in ps):
                compare(dict(lines[0],folio=''),'all covered folios · units',sum(p['units'] for p in ps),sum(val(r,'quantity') for r in lines),D('.000001'))
    return rows
