"""Compute integer-millimetre frame layouts and issue inventory-aware fitting slips."""
from dataclasses import asdict, dataclass
from fractions import Fraction
from secrets import token_urlsafe

from domain import briefs, frames, print_runs, protect_zones, stock
from domain.contract import require_int, require_text
from runtime.errors import BusinessError


@dataclass(frozen=True)
class Cut:
    keep_start: int
    keep_end: int
    trim_before: int
    trim_after: int
    mat_before: int
    mat_after: int


@dataclass(frozen=True)
class Fit:
    x: Cut
    y: Cut
    rotation: int
    lost: Fraction
    ratio_gap: Fraction

    @property
    def mat_total(self):
        return self.x.mat_before + self.x.mat_after + self.y.mat_before + self.y.mat_after

    def key(self):
        return self.lost, self.mat_total, self.ratio_gap, self.rotation


def clamp(target, start, end):
    return max(start, min(end, target))


def axis(length, showing, bed, left, right, safety, mat_limit):
    visible = min(length, showing)
    board = showing-visible
    if (board+1)//2 > mat_limit:
        return None
    earliest = max(0,right+safety-visible)
    latest = min(length-visible,left-safety)
    if earliest>latest:
        return None
    first = clamp((length-visible)//2,earliest,latest)
    last = first+visible
    retained = min(length,bed)
    if retained<visible:
        return None
    earliest_cut = max(0,last-retained)
    latest_cut = min(length-retained,first)
    cut = clamp((length-retained)//2,earliest_cut,latest_cut)
    return Cut(first,last,cut,length-retained-cut,board//2,board-board//2)


def protected_rect(paper, zone):
    width, height = paper['actual_width_mm'], paper['actual_height_mm']
    def floor(value, edge):
        return value*edge//10_000
    def ceil(value, edge):
        return (value*edge+9_999)//10_000
    return (floor(zone['left_bp'],width),floor(zone['top_bp'],height),
            ceil(zone['right_bp'],width),ceil(zone['bottom_bp'],height))


def fit(paper, zone, params, frame):
    width,height=paper['actual_width_mm'],paper['actual_height_mm']
    left,top,right,bottom=protected_rect(paper,zone)
    sizes=((frame['visible_width_mm'],frame['visible_height_mm'],frame['bed_width_mm'],frame['bed_height_mm'],0),)
    if frame['allow_turn'] and params['allow_rotation']:
        sizes+=((frame['visible_height_mm'],frame['visible_width_mm'],frame['bed_height_mm'],frame['bed_width_mm'],90),)
    options=[]
    for view_w,view_h,bed_w,bed_h,turn in sizes:
        x=axis(width,view_w,bed_w,left,right,params['margin_mm'],params['mat_limit_mm'])
        y=axis(height,view_h,bed_h,top,bottom,params['margin_mm'],params['mat_limit_mm'])
        if x is None or y is None:
            continue
        shown=(x.keep_end-x.keep_start)*(y.keep_end-y.keep_start)
        loss=Fraction(width*height-shown,width*height)
        if loss*10_000>params['crop_limit_bp']:
            continue
        gap=Fraction(abs(width*view_h-height*view_w),height*view_h)
        options.append(Fit(x,y,turn,loss,gap))
    return min(options,key=Fit.key,default=None)


def state(conn, ref):
    spec=briefs.read_live(conn,ref)
    if spec is None:
        return None
    zone=protect_zones.read_live(conn,spec['protect_zones_ref'])
    paper=print_runs.read_live(conn,zone['print_runs_ref'])
    if paper['coated_surface'] in {'curing','reprint'}:
        return None
    return spec,zone,paper


def source_stock(conn, frame):
    rows=conn.execute('SELECT * FROM stock_current WHERE frames_ref=? AND withdrawn=0 ORDER BY ref',(frame['ref'],))
    for active in rows:
        if active['lot_sku']==frame['sku'] and active['on_sale'] and active['usable_units']>0:
            yield active


def reserved_units(conn, frame, inventory):
    holds = conn.execute(
        'SELECT fitting,units,versions FROM fitting_holds WHERE lot=? AND canceled=0',
        (inventory['ref'],),
    )
    reserved = 0
    for hold in holds:
        source = state(conn, hold['fitting'])
        if source is not None and hold['versions'] == version_key(revisions(source, frame, inventory)):
            reserved += hold['units']
    return reserved


def layout(value):
    return {'x':asdict(value.x),'y':asdict(value.y),'rotation_degrees':value.rotation,
            'visible_loss_bp':(value.lost*10_000).__ceil__(),'mat_total_mm':value.mat_total}


def options(conn, context, finish, *, include_held=False):
    spec,zone,paper=context
    for snapshot in conn.execute('SELECT ref FROM frames_current WHERE withdrawn=0 ORDER BY ref'):
        frame=frames.read_live(conn,snapshot['ref'])
        if not frame or (finish and finish!=frame['finish']):
            continue
        result=fit(paper,zone,spec,frame)
        if result is None:
            continue
        for inventory in source_stock(conn,frame):
            remaining=inventory['usable_units']-reserved_units(conn,frame,inventory)
            if include_held or remaining>=spec['copies']:
                yield (frame,inventory,result,remaining)


def revisions(source, frame, inventory):
    spec,zone,paper=source
    return [spec['revision'],zone['revision'],paper['revision'],frame['revision'],inventory['revision']]


def version_key(values):
    return ','.join(map(str, values))


def list_fits(conn, body, role):
    ref=require_text(body,'fitting',limit=80)
    finish=require_text(body,'finish',limit=30,default='',allow_empty=True)
    limit=require_int(body,'limit',1,20,default=8)
    source=state(conn,ref)
    if source is None:
        return {'status':'needs_review','reason':'fitting_or_print_not_ready','fits':[]}
    candidates=sorted(options(conn,source,finish),key=lambda c:(c[2].key(),c[0]['price_cents'],c[0]['ref'],c[1]['ref']))
    return {'status':'available' if candidates else 'no_fit','fitting':ref,'protected_rect_mm':list(protected_rect(source[2],source[1])),
            'paper_mm':[source[2]['actual_width_mm'],source[2]['actual_height_mm']],
            'fits':[{'profile':frame['ref'],'lot':inventory['ref'],'sku':frame['sku'],'remaining':available,
                     'revisions':revisions(source,frame,inventory),'layout':layout(choice)}
                    for frame,inventory,choice,available in candidates[:limit]]}


def issue(conn,body,role):
    fitting=require_text(body,'fitting',limit=80)
    lot=require_text(body,'lot',limit=80)
    identity=require_text(body,'request',limit=80)
    version_data=body.get('revisions')
    if not isinstance(version_data,list) or len(version_data)!=5 or any(type(value) is not int or value<1 for value in version_data):
        raise BusinessError('Use all five current revision numbers',400,code='invalid_revision_vector')
    context=state(conn,fitting)
    if context is None:
        raise BusinessError('Fitting cannot be cut at the moment',code='stale_fitting')
    option=next((item for item in options(conn,context,'',include_held=True) if item[1]['ref']==lot),None)
    if option is None or revisions(context,option[0],option[1])!=version_data:
        raise BusinessError('Print, frame or stock changed; request a new layout',code='stale_fitting')
    before=conn.execute('SELECT * FROM fitting_holds WHERE request=?',(identity,)).fetchone()
    if before is not None:
        if before['lot']!=lot or before['fitting']!=fitting or before['versions']!=version_key(version_data) or before['canceled']:
            raise BusinessError('Request already describes a different or closed fitting',code='hold_conflict')
        return {'status':'held','ticket':before['ticket'],'revisions':version_data}
    copies=context[0]['copies']
    if option[3]<copies:
        raise BusinessError('There are too few unreserved frames',code='stock_shortage')
    ticket=token_urlsafe(18)
    conn.execute('INSERT INTO fitting_holds VALUES(?,?,?,?,?,?,0)',
                 (ticket,identity,fitting,lot,copies,version_key(version_data)))
    return {'status':'held','ticket':ticket,'revisions':version_data}


def inspect_hold(conn, body, role):
    ticket=require_text(body,'ticket',limit=24)
    row=conn.execute('SELECT * FROM fitting_holds WHERE ticket=?',(ticket,)).fetchone()
    if row is None or row['canceled']:
        return {'status':'unavailable','reason':'ticket_not_open'}
    context=state(conn,row['fitting'])
    option=next((item for item in options(conn,context,'',include_held=True) if item[1]['ref']==row['lot']),None) if context else None
    if option is None or row['versions']!=version_key(revisions(context,option[0],option[1])):
        return {'status':'needs_requote','reason':'sources_revised'}
    if option[1]['usable_units']<reserved_units(conn,option[0],option[1]):
        return {'status':'needs_requote','reason':'stock_recount'}
    return {'status':'held','layout':layout(option[2]),'lot':row['lot'],'units':row['units']}


def release(conn, body, role):
    ticket=require_text(body,'ticket',limit=24)
    changed=conn.execute('UPDATE fitting_holds SET canceled=1 WHERE ticket=? AND canceled=0',(ticket,)).rowcount
    return {'status':'released' if changed else 'not_open','ticket':ticket}
