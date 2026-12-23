"""Kør i PyCharm med Python 3.10+."""
import os
import re
import json
import random
import webbrowser
from pathlib import Path
from decimal import Decimal

ROOT = Path(__file__).resolve().parent


def demo():
    names = ['Vesterbro FC', 'Baggårdens BK', 'Nordhavn', 'Østerbro United',
             'Amager Athletic', 'Rødovre IF', 'Valby City', 'Fremad Islands Brygge',
             'Vanløse', 'Frederiksberg 09']
    rng = random.Random(43)
    rounds = []
    for week in range(1, 16):
        order = names.copy()
        rng.shuffle(order)
        if week >= 11:
            # Nr. 2 møder rundens bedste alle fem gange.
            order.remove(names[1])
            order.remove(names[week - 9])
            order = [names[week - 9], names[1]] + order
        scores = {name: 100-i for i, name in enumerate(order)}
        if week == 4:
            scores[order[1]] = 100
        pairs = order[2:] if week >= 11 or week == 4 else order[:]
        rng.shuffle(pairs)
        if len(pairs) == 8:
            pairs = order[:2] + pairs
        rounds.append([(a, scores[a], b, scores[b]) for a,b in zip(pairs[::2], pairs[1::2])])
    return rounds


def calculate(matches):
    scores = {}
    for a, x, b, y in matches:
        if a == b or a in scores or b in scores:
            raise ValueError('Et hold optræder flere gange i samme runde.')
        scores.update({a: x, b: y})
    if len(scores) != 10:
        raise ValueError('Forventer fem kampe med ti forskellige hold pr. runde.')
    rows = {}
    for a, x, b, y in matches:
        for team, other in [(a,b), (b,a)]:
            s = scores[team]
            p = 3 if s > scores[other] else int(s == scores[other])
            # Heltal i niendedele, så afrunding aldrig påvirker placeringer.
            units = sum(3 if s > v else int(s == v)
                        for t,v in scores.items() if t != team)
            rows[team] = dict(p=p, units=units, opponent=other)
    return rows


def field(obj, *names):
    if isinstance(obj, dict):
        for name in names:
            if obj.get(name) is not None:
                return obj[name]
    return None


def unpack(data):
    """Fantrax-adapter. Afvis ukendt struktur uden at logge værdier."""
    games = data if isinstance(data, list) else field(data, 'matchups','matchupScores','scores','games')
    if isinstance(games, dict):
        games = list(games.values())
    def side(game, prefix):
        team = field(game, prefix+'Team', prefix) or {}
        tid = field(team,'teamId','id') or field(game,prefix+'TeamId')
        name = field(team,'teamName','name') or field(game,prefix+'TeamName')
        value = field(team,'score','points','fantasyPoints','totalPoints','totalScore')
        if value is None:
            value = field(game, prefix+'Score',prefix+'TeamScore',prefix+'Points',prefix+'TeamPoints',prefix+'FantasyPoints')
        score = Decimal(str(value))
        if not tid or not name or not score.is_finite():
            raise ValueError
        return str(tid), str(name), score
    try:
        if not isinstance(games,list) or not games:
            raise ValueError
        return [(side(g,'away'), side(g,'home')) for g in games]
    except (ValueError,TypeError,ArithmeticError):
        def keys(d):
            return ', '.join(d.keys()) if isinstance(d,dict) else type(d).__name__
        sample = games[0] if isinstance(games,list) and games else None
        raise ValueError(f'Kan ikke læse kampe. Svarfelter [{keys(data)}], kampfelter [{keys(sample)}]. Tjek runde og API-format.') from None


def records(obj):
    if isinstance(obj, dict):
        if 'teamId' in obj and 'rank' in obj:
            yield obj
        else:
            for value in obj.values():
                yield from records(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from records(value)


def completed(table):
    # For vores liga med én kamp pr. hold i hver runde.
    counts = set()
    for row in table.values():
        record = str(row.get('points', '')).strip()
        if not re.fullmatch(r'\d+-\d+-\d+', record):
            return None
        counts.add(sum(map(int, record.split('-'))))
    return counts.pop() if len(counts) == 1 else None


def live(cfg):
    import requests
    league = (cfg.get('FANTRAX_LEAGUE_ID') or '').strip()
    key = (cfg.get('FANTRAX_API_KEY') or '').strip()
    last = (cfg.get('LAST_GW') or '').strip().lower()
    if not key or not league:
        raise ValueError('Udfyld FANTRAX_API_KEY og FANTRAX_LEAGUE_ID.')
    with requests.Session() as session:
        def fetch(method, **params):
            response = session.get(
                'https://www.fantrax.com/fxea/general/' + method,
                params=dict(leagueId=league, apiKey=key, **params),
                headers={'User-Agent': 'TableOfJustice/2.0'},
                timeout=25, allow_redirects=False)
            if response.status_code != 200:
                raise ValueError(f'Fantrax {method} gav HTTP {response.status_code}.')
            response.encoding = 'utf-8'
            data = response.json(parse_float=Decimal)
            if not isinstance(data, (list, dict)) or isinstance(data, dict) and 'error' in data:
                raise ValueError(f'Fantrax afviste {method}. Tjek nøgle, liga og runde.')
            return data

        table = {str(r['teamId']): r for r in records(fetch('getStandings'))}
        if len(table) != 10:
            raise ValueError('Forventer ti hold i Fantrax-stillingen.')
        count = completed(table)
        end = count if last == 'auto' else int(last) if last.isdigit() else None
        if not end or not 1 <= end <= 100:
            raise ValueError('Kunne ikke bestemme antal runder. Angiv LAST_GW som et tal.')
        rounds, names = [], {}
        for week in range(1, end + 1):
            print(f'Henter runde {week} af {end}')
            data = fetch('getMatchupScores', period=week)
            if str(field(data, 'period','periodNumber','scoringPeriodNumber')) != str(week):
                raise ValueError(f'Fantrax bekræftede ikke runde {week}.')
            games = []
            for (a, an, x), (b, bn, y) in unpack(data):
                names.update({a: an, b: bn})
                games.append((a, x, b, y))
            if {t for a, _, b, _ in games for t in (a, b)} != set(table):
                raise ValueError(f'Hold i runde {week} matcher ikke stillingen.')
            rounds.append(games)
    if len(set(names.values())) != 10:
        raise ValueError('To hold har identiske navne.')
    ranks = {names[k]: int(v['rank']) for k,v in table.items()}
    if count is not None and count != end:
        print('Perioden afviger fra Fantrax-stillingen. Bruger lokale placeringer.')
        ranks = {}
    return [[(names[a], x, names[b], y) for a,x,b,y in games] for games in rounds], ranks


def build(rounds, is_demo, official_ranks=None):
    weeks = [calculate(games) for games in rounds]
    if not weeks or any(w.keys() != weeks[0].keys() for w in weeks):
        raise ValueError('Kontrollér hold i de valgte runder.')
    content = json.dumps(dict(demo=is_demo, weeks=weeks, officialRanks=official_ranks or {}),
                         ensure_ascii=False).replace('<', r'\u003c')
    html = TEMPLATE.replace('/*DATA*/', content)
    path = ROOT / ('Demo.html' if is_demo else 'index.html')
    pending = path.with_suffix('.html.tmp')
    pending.write_text(html, encoding='utf-8')
    pending.replace(path)
    return path


def main():
    from dotenv import dotenv_values
    import requests
    cfg = {**dotenv_values(ROOT / '.env'), **os.environ}
    try:
        games, ranks = live(cfg)
        path = build(games, False, ranks)
    except requests.RequestException:
        raise SystemExit('Kunne ikke hente JSON fra Fantrax. Tjek forbindelsen.') from None
    except ValueError as exc:
        secret = (cfg.get('FANTRAX_API_KEY') or '').strip()
        raise SystemExit(str(exc).replace(secret, '[skjult]') if secret else str(exc)) from None
    print(f'Klar til GitHub Pages – {path}')
    if not os.getenv('GITHUB_ACTIONS'):
        webbrowser.open(path.as_uri())


# Indbygget skabelon med formkurve og podier. Ingen ekstern HTML-fil kræves.
TEMPLATE = r'''<!doctype html><html lang="da"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Table of Justice</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#09121c;color:#edf4fc;font:15px system-ui;font-variant-numeric:tabular-nums}
main{width:min(1130px,94%);margin:34px auto}header,.bar,.filters,.line{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header,.bar{justify-content:space-between}h1{font-size:clamp(30px,5vw,47px);letter-spacing:-.055em;margin:8px 0 16px}
h2{font-size:21px;letter-spacing:-.03em;margin:0}small,b.label{color:#7eeed0;font-size:12px;letter-spacing:2px;font-weight:750}
p,details,label{color:#a6bad0;font-size:14px;line-height:1.55}input,select,button{font:inherit;color:inherit;cursor:pointer}
input,select,.chip{background:#122234;border:1px solid #304358;border-radius:8px;padding:9px;color:white}input{width:165px;cursor:text}select{max-width:100%}
section{background:#101d2c;border:1px solid #233448;border-radius:15px;margin:17px 0 24px;overflow:hidden}
.scroll{overflow:auto}table{width:100%;border-collapse:collapse;white-space:nowrap}td,th{text-align:right;padding:10px 12px;border-bottom:1px solid #223348}
th{background:#162639;color:#afc4db;font-size:13px}button{border:none;background:none;padding:0}
td:nth-child(2),th:nth-child(2){text-align:left;font-weight:650;position:sticky;left:0;background:#101d2c}th:nth-child(2){background:#162639}
td:last-child,th:last-child{padding-right:20px}tbody tr:hover td{background:#1b3045}
.diff{display:inline-block;min-width:60px;text-align:center;padding:4px;border-radius:6px;font-weight:650}
i{display:inline-grid;place-items:center;font:700 12px system-ui;width:23px;height:24px;border-radius:5px;margin-left:4px;color:#081822;background:#edbd69}
.win{background:#5fdfb5}.loss{background:#ff8388}.accent{color:#72ebcd;font-weight:bold}
.pad{padding:21px}.grid{display:grid;grid-template-columns:1fr 1.65fr;gap:26px}.rank{display:flex;width:100%;gap:9px;align-items:center;font-size:14px;text-align:left;padding:7px;border-radius:6px}
.rank span{flex:1}.rank.active{background:#1c3942;color:#85f3d9}.rank:hover{background:#273c53}svg{width:100%;display:block}
summary{cursor:pointer}details{margin:12px 0}.note{margin:0;padding:13px 18px;font-size:13px}
@media(max-width:750px){.grid{grid-template-columns:1fr}.pad{padding:14px}td,th{padding:9px 7px;font-size:13px}td:nth-child(2){max-width:128px;white-space:normal}main{margin:20px auto}.filters{gap:7px}input{width:100%}}
[hidden]{display:none!important}
#panel{--tone:#7eeed0;--soft:#1c3942}
#panel[data-mode="2"]{--tone:#ff9e9e;--soft:#402834}
.tabs,.scope{display:flex;position:relative;background:#0d1927;border:1px solid #293d51;border-radius:13px;padding:4px;isolation:isolate}
.tabs{margin:0 auto 25px;max-width:660px;touch-action:pan-y}
.tabs:before{content:"";position:absolute;inset:4px auto 4px 4px;width:calc((100% - 8px)/3);border-radius:9px;background:var(--tone);transform:translateX(var(--offset,0%));transition:transform .23s ease,background .23s;z-index:-1}
.tabs button,.scope button{flex:1;padding:12px 3px;color:#bbcadc;font-weight:650;font-size:15px}
.tabs button[aria-pressed=true]{color:#09121c}
.scope button{padding:7px 12px;font-size:13px;border-radius:9px;white-space:nowrap}
.scope button[aria-pressed=true],#panel .rank.active{background:var(--soft);color:var(--tone)}
#panel .label{color:var(--tone)}
#podium{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));align-items:end;gap:6px;max-width:790px;margin:12px auto 0}
.podiumWrap{background:radial-gradient(ellipse at center bottom,#243448,transparent 71%);padding:16px 3% 0}
.step{min-width:0;text-align:center;--metal:#c3d6e8}
.step:nth-child(2){--metal:#ffda80}
.step:last-child{--metal:#e7a47d}
.step button{display:block;width:100%;padding:7px 2px;overflow-wrap:anywhere;line-height:1.28;font-weight:650;border-radius:8px}
.step button:hover,.step button[aria-pressed=true]{background:var(--soft)}
.step strong{display:block;font-size:23px;margin-top:3px;color:var(--tone)}
.plinth{margin-top:11px;display:grid;place-items:center;height:73px;border-radius:8px 8px 0 0;background:linear-gradient(180deg,#394c61,#1b2b40);border-top:3px solid var(--metal);color:var(--metal);font-size:30px;font-weight:800}
.step:nth-child(2) .plinth{height:105px;background:linear-gradient(#544936,#282932)}
.step:last-child .plinth{height:51px;background:linear-gradient(#563c34,#28232a)}
.podiumWrap p{margin:0;text-align:center}
.rank{overflow-wrap:anywhere}
#focusName{overflow-wrap:anywhere}
.grid>div{min-width:0}
#panel svg{touch-action:pan-y}
#panel .rank span{min-width:0}
#chartLabel{font-size:13px;color:var(--tone);min-height:1.6em}
@media(max-width:600px){
.tabs button,.step button{font-size:12px}
.tabs button{min-height:45px;padding:5px 2px}
.step strong{font-size:17px}
.scope{width:100%}.scope button{padding:8px 5px}
#panel .grid>div:last-child{grid-row:1}
.podiumWrap{padding:12px 5px 0}
}
@media(prefers-reduced-motion:reduce){.tabs:before{transition:none}}
</style>
<main>
<header><small id="source"></small><button class="chip" id="reset">Hele sæsonen ↺</button></header>
<h1>Table of Justice</h1>
<div class="bar"><h2 id="period"></h2><div class="filters"><label>Fra <select id="start"></select></label><label>Til <select id="end"></select></label><input id="query" placeholder="Søg efter hold …" aria-label="Søg efter hold" type="search"></div></div>
<section><div class="scroll"><table><thead><tr id="head"></tr></thead><tbody id="body"></tbody></table></div>
<p class="note">Grøn betyder flere point eller en bedre placering end forventet. &nbsp; V = sejr · U = uafgjort · T = nederlag · Nyeste kamp til højre.</p></section>
<div id="panel" data-mode="0">
<div class="tabs" id="tabs" role="group" aria-label="Visning">
<button id="mode0" aria-pressed="true">Formkurve</button>
<button id="mode1" aria-pressed="false">Den heldigste</button>
<button id="mode2" aria-pressed="false">Den uheldigste</button>
</div>
<div class="bar"><h2 id="heading"></h2>
<div class="scope" id="scope" role="group" aria-label="Periode for held" hidden>
<button id="full">Hele sæsonen</button><button id="recent">Seneste 5</button>
</div><b class="label" id="window"></b></div>
<section>
<div class="podiumWrap" id="awards" hidden>
<p id="intro"></p><div id="podium"></div>
</div>
<div class="pad grid"><div><b class="label" id="rankTitle"></b><p>Vælg et hold for at se kurven.</p><div id="ranking"></div></div>
<div><h2 id="focusName"></h2><p id="stat"></p><div id="plot"></div>
<div id="chartLabel" aria-live="polite"></div><p id="explain"></p></div></div>
</section>
</div>
<details><summary>Sådan beregnes tabellen</summary>
<p>Hver runde giver 3 point for en sejr, 1 for uafgjort og 0 for nederlag. xPoint er gennemsnittet af de point, holdet ville få mod hver af de ni andre. Nr. 2 får 24/9 ≈ 2,67 xPoint. Vi afrunder først ved visning.</p>
<p>Δ point = point − xPoint. Δ plads = xPlads − plads. Hele sæsonen bruger Fantrax’ officielle placeringer, når de er tilgængelige. I andre perioder deles pladsen ved pointlighed. Søgning skjuler kun rækker. Formkurven følger tabellens ugevalg. Held og uheld har deres eget periodevalg. Lige værdier deler medalje. En streg betyder, at pladsen er tom. Formlisten bruger højst de sidste fem.</p></details>
</main>
<script>
const {demo,weeks,officialRanks={}}=/*DATA*/;
const $=id=>document.getElementById(id), names=Object.keys(weeks[0]);
const fmt=n=>n.toLocaleString('da-DK',{minimumFractionDigits:2,maximumFractionDigits:2});
const esc=s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const cols=['Plads','Hold','Point','xPoint','Δ point','xPlads','Δ plads','Form · 5','xPoint · 5'];
let sort=0, dir=1, chosen=null;
$('source').textContent=(demo?'DEMODATA':'FANTRAX')+'  /  10 HOLD';
for(const id of ['start','end']) weeks.forEach((_,i)=>$(id).add(new Option('GW '+(i+1),i+1)));
$('end').value=weeks.length;
function diff(n,place=false){
 const color=n>0?'100,239,188':n<0?'255,133,145':'175,195,215';
 return '<span class="diff" style="color:rgb('+color+');background:rgba('+color+','+Math.min(.29,.06+Math.abs(n)*.04)+')">'+(n>0?'+':'')+(place?n:fmt(n))+'</span>';
}
function render(){
 $('plot').onpointermove=$('plot').onpointerdown=null;
 const a=+$('start').value,b=+$('end').value, span=weeks.slice(a-1,b), count=Math.min(5,span.length);
 const sum=(arr,name,key)=>arr.reduce((s,w)=>s+w[name][key],0);
 const rows=names.map(name=>{
   const p=sum(span,name,'p'),u=sum(span,name,'units'),last=span.slice(-5);
   return [0,name,p,u,p*9-u,0,0,sum(last,name,'p'),sum(last,name,'units')];
 });
 for(const r of rows){
   r[0]=(!demo && a===1 && b===weeks.length && Object.hasOwn(officialRanks,r[1]))
     ? Number(officialRanks[r[1]]) : 1+rows.filter(t=>t[2]>r[2]).length;
   r[5]=1+rows.filter(t=>t[3]>r[3]).length;
   r[6]=r[5]-r[0];
 }
 $('period').textContent=a===b?'GW '+a:'GW '+a+' – '+b;
 $('window').textContent='GW '+(b-count+1)+' – '+b+' · MAKS. '+(3*count);
 $('head').innerHTML=cols.map((c,i)=>'<th><button data-sort="'+i+'">'+c.replace('· 5','· '+count)+(sort===i?(dir===1?' ↑':' ↓'):' ↕')+'</button></th>').join('');
 const cmp=(i,d)=>(x,y)=>d*(i===1?x[1].localeCompare(y[1],'da'):x[i]-y[i])||x[1].localeCompare(y[1],'da');
 const hits=rows.sort(cmp(sort,dir)).filter(r=>r[1].toLowerCase().includes($('query').value.trim().toLowerCase()));
 $('body').innerHTML=hits.map(r=>{
   const form=span.slice(-5).map((w,j)=>{
     const {p,opponent}=w[r[1]];
     return '<i title="GW '+(b-count+j+1)+' mod '+esc(opponent)+'" class="'+(p===3?'win':p===0?'loss':'')+'">'+['T','U','','V'][p]+'</i>';
   }).join('');
   return '<tr>'+[r[0],esc(r[1]),'<b>'+r[2]+'</b>',fmt(r[3]/9),diff(r[4]/9),r[5],diff(r[6],true),form,'<b class="accent">'+fmt(r[8]/9)+'</b>'].map(c=>'<td>'+c+'</td>').join('')+'</tr>';
 }).join('')||'<tr><td colspan="9">Ingen hold fundet</td></tr>';
 renderPanel(span,a,b,sum);
}
let mode=0, recent=false;
const signed=v=>(v>0?'+':'')+fmt(v/9);
function renderPanel(span,a,b,sum){
 const luck=mode!==0;
 const period=luck?(recent?weeks.slice(-5):weeks):span;
 const end=luck?weeks.length:b, first=end-period.length+1;
 const slice=luck?period:period.slice(-5);
 const metric=(arr,n)=>luck?9*sum(arr,n,'p')-sum(arr,n,'units'):sum(arr,n,'units');
 const format=v=>luck?signed(v):fmt(v/9);
 const order=mode===2?1:-1;
 const teams=names.map((n,id)=>({n,id,v:metric(slice,n)}))
   .sort((x,y)=>order*(x.v-y.v)||x.n.localeCompare(y.n,'da'));
 teams.forEach((t,i)=>t.rank=teams.findIndex(x=>x.v===t.v)+1);
 const selected=teams.find(t=>t.n===chosen)||teams[0];
 $('panel').dataset.mode=mode;
 $('tabs').style.setProperty('--offset',mode*100+'%');
 for(let i=0;i<3;i++) $('mode'+i).setAttribute('aria-pressed',String(i===mode));
 $('awards').hidden=$('scope').hidden=!luck;
 $('full').setAttribute('aria-pressed',String(!recent));
 $('recent').setAttribute('aria-pressed',String(recent));
 $('heading').textContent=['Hvem er stærkest lige nu?','Hvem har fået flest ekstra point?','Hvem har mistet flest point?'][mode];
 $('window').textContent='GW '+(end-slice.length+1)+' – '+end+(luck?'':' · MAKS. '+3*slice.length);
 $('rankTitle').textContent=luck?'POINT MINUS XPOINT':'FORM EFTER XPOINT';
 $('intro').textContent=(mode===2?'Størst underskud':'Størst overskud')+' i forhold til xPoint. Tryk på et hold for at se udviklingen.';
 $('ranking').innerHTML=teams.map(t=>`<button class="rank ${t===selected?'active':''}" aria-pressed="${t===selected}" data-index="${t.id}">${t.rank}<span>${esc(t.n)}</span><b>${format(t.v)}</b></button>`).join('');
 if(luck){
   // Konkurrenceplaceringer. Alle med samme placering får samme medalje.
   $('podium').innerHTML=[2,1,3].map(rank=>{
     const winners=teams.filter(t=>t.rank===rank && (mode===1?t.v>0:t.v<0));
     const buttons=winners.map(t=>`<button data-index="${t.id}" aria-pressed="${t===selected}">${esc(t.n)}<strong>${format(t.v)}</strong></button>`).join('');
     return `<div class="step">${buttons||'—'}<div class="plinth" aria-label="Plads ${rank}">${rank}</div></div>`;
   }).join('');
 }
 $('focusName').textContent=selected.n;
 $('stat').textContent=sum(slice,selected.n,'p')+' point  /  '+fmt(sum(slice,selected.n,'units')/9)+' xPoint  ·  '+(luck?signed(selected.v)+' i forskel':'Seneste '+slice.length+' runder i perioden');
 $('explain').textContent=luck?'Kurven viser den samlede forskel mellem point og xPoint fra periodens start. Over nul er held, under nul er uheld. Begge visninger bruger samme fortegn.':'Hvert punkt viser summen af xPoint i de seneste fem runder. Den stiplede linje viser ligaens gennemsnit. Kun hele femrundersperioder inden for dit valg tæller med.';
 $('chartLabel').textContent='';
 if(!luck && period.length<5){$('plot').textContent='Vælg mindst fem runder for at se kurven.';return}
 const vals=names.map(n=>luck?period.map((_,j)=>metric(period.slice(0,j+1),n)):
    period.slice(4).map((_,j)=>metric(period.slice(j,j+5),n)));
 const data=vals[selected.id], avg=data.map((_,j)=>vals.reduce((s,v)=>s+v[j],0)/names.length);
 const step=luck?Math.max(1,Math.ceil(Math.max(...vals.flat().map(Math.abs))/27)):3;
 const ticks=luck?[-3,-2,-1,0,1,2,3].map(v=>v*step):[0,3,6,9,12,15];
 const min=ticks[0],max=ticks.at(-1),startGW=first+(luck?0:4);
 const x=j=>data.length===1?320:48+539*j/(data.length-1),y=v=>235-(v/9-min)*208/(max-min);
 const line=arr=>arr.map((v,j)=>x(j)+','+y(v)).join(' ');
 const describe=j=>'GW '+(startGW+j)+' · '+format(data[j])+(luck?' point i forskel':' xPoint');
 const tone=mode===2?'#ff9e9e':'#72ebcd';
 $('plot').innerHTML=`<svg viewBox="0 0 630 280" role="img" aria-label="${luck?'Akkumuleret held':'Rullende xPoint'}">
 ${ticks.map(t=>`<path d="M48 ${y(t*9)}H588" stroke="${t===0?'#889db2':'#304156'}" stroke-dasharray="${t===0?'6 4':'none'}"/><text x="37" text-anchor="end" y="${y(t*9)+6}" font-size="18" fill="#aec2d8">${t}</text>`).join('')}
 ${luck?'':`<polyline points="${line(avg)}" stroke="#acbbd1" stroke-width="2" stroke-dasharray="6 6" fill="none"/>`}
 <polyline points="${line(data)}" stroke="${tone}" stroke-width="4" stroke-linejoin="round" fill="none"/>
 ${data.map((v,j)=>`<circle cx="${x(j)}" cy="${y(v)}" r="${data.length>24?3:5}" fill="${tone}"><title>${describe(j)}</title></circle>${(data.length-1-j)%Math.ceil(data.length/6)===0?`<text x="${x(j)}" text-anchor="middle" y="266" font-size="18" fill="#adc3da">GW${startGW+j}</text>`:''}`).join('')}</svg>`;
 const plot=$('plot');
 $('chartLabel').textContent=describe(data.length-1);
 plot.onpointermove=plot.onpointerdown=e=>{
    const rect=plot.getBoundingClientRect();
    const j=Math.round(((e.clientX-rect.left)*630/rect.width-48)/539*(data.length-1));
    $('chartLabel').textContent=describe(Math.max(0,Math.min(data.length-1,j)));
 };
}
function switchMode(next){
 mode=Math.min(2,Math.max(0,next));chosen=null;render();
}
for(let i=0;i<3;i++)$('mode'+i).onclick=()=>switchMode(i);
$('tabs').onkeydown=e=>{
 if(['ArrowRight','ArrowLeft'].includes(e.key)){
   e.preventDefault();switchMode(mode+(e.key==='ArrowRight'?1:-1));$('mode'+mode).focus();
 }
};
let touch;
$('tabs').ontouchstart=e=>{touch=e.touches[0]};
$('tabs').ontouchend=e=>{
 if(!touch)return;
 const dx=e.changedTouches[0].clientX-touch.clientX;
 if(Math.abs(dx)>35){e.preventDefault();switchMode(mode+(dx<0?1:-1))}
 touch=null;
};
$('full').onclick=()=>{recent=false;chosen=null;render()};
$('recent').onclick=()=>{recent=true;chosen=null;render()};
$('head').onclick=e=>{if(e.target.dataset.sort===undefined)return;const i=+e.target.dataset.sort;dir=i===sort?-dir:([0,1,5].includes(i)?1:-1);sort=i;render()};
$('podium').onclick=$('ranking').onclick=e=>{const btn=e.target.closest('button');if(btn){chosen=names[+btn.dataset.index];render()}};
$('query').oninput=render;
for(const id of ['start','end']) $(id).onchange=()=>{if(+$('start').value>+$('end').value)$(id==='start'?'end':'start').value=$(id).value;chosen=null;render()};
$('reset').onclick=()=>{$('start').value=1;$('end').value=weeks.length;$('query').value='';chosen=null;sort=0;dir=1;recent=false;render()};
render();
</script></html>
'''

if __name__ == '__main__':
    main()
