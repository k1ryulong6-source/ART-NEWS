const assert = require('node:assert/strict');
const test = require('node:test');
const C = require('../frontend/core.js');
const X = require('../frontend/exhibitions.js');

const today = '2026-11-25';
const row = (id, extra = {}) => ({
  id, title_original: id, country: 'JP', prefecture: '13', venue: id, timezone: 'Asia/Tokyo',
  start_date: '2026-11-18', end_date: '2026-12-20', date_precision: 'day', last_seen: today,
  status: 'scheduled', types: ['installation'], ...extra
});
const filters = { scope: 'JP', prefecture: 'all', medium: 'all', stage: 'all', personal: 'all',
  query: '', sort: 'recommended', today: () => today };
const important = {tier:3, programme:3, support:1};

test('a small show closing tomorrow survives independent of importance and canceled or stale dates do not alert', () => {
  const ordinary = row('local', { end_date: '2026-11-26' });
  const big = row('biennale', { recommendation: important });
  const paused = row('cancelled', { end_date: '2026-11-26', status: 'cancelled' });
  const stale = row('stale', { end_date: '2026-11-26', last_seen: '2026-10-11' });
  assert.deepEqual(X.rank(C,[ordinary,big,paused,stale],new Map(),{...filters,stage:'closing'}).map(r => r.id), ['local']);
  assert.equal(X.rank(C,[ordinary,big],new Map(),filters)[0].id,'biennale');
});

test('conflicting credible dates surface the earlier risk and keep the underlying item', () => {
  const exhibit = row('work', { date_conflict: true, evidence: [
    { source:'museum', start:'2026-11-18', end:'2026-12-20', last_seen:today, status:'scheduled' },
    { source:'directory', start:'2026-11-18', end:'2026-11-27', last_seen:today, status:'scheduled' }
  ]});
  assert.equal(X.closingDays(C,exhibit,today),2);
});

test('top 100 fills the ranking in importance order and the upcoming ranking has its own eligible shows', () => {
  const regular = Array.from({length:110},(_,i)=>row(`tokyo-${i}`,{venue:'館A'}));
  const top = row('festival',{recommendation:important,venue:'館A'});
  const special = row('special',{recommendation:{tier:2,programme:1,support:1}});
  const future = row('future',{recommendation:important,start_date:'2026-12-02'});
  const next = row('opening-tomorrow',{start_date:'2026-11-26'});
  const all = [...regular,top,special,future,next];
  const active = X.rank(C,all,new Map(),{...filters,stage:'top'});
  assert.equal(active.length,100);
  assert.deepEqual(active.slice(0,2).map(r=>r.id),['festival','special']);
  assert.ok(active.every(r=>r.phase === 'active'));
  assert.deepEqual(X.rank(C,all,new Map(),{...filters,stage:'upcoming',sort:'new'}).map(r=>r.id),['future','opening-tomorrow']);
  assert.equal(X.rank(C,all,new Map(),filters).length,114);
});

test('closing date breaks a tie without changing importance or tiers', () => {
  const older = row('older',{flags:['festival','special'],start_date:'2026-09-01',end_date:'2026-11-26'});
  const recent = row('recent',{start_date:'2026-11-24'});
  const ranked = X.rank(C,[older,recent],new Map(),{...filters,stage:'top'});
  assert.deepEqual(ranked.map(r=>[r.id,r.importance]),[['older',1],['recent',1]]);
  assert.deepEqual(X.rank(C,[older,recent],new Map(),{...filters,stage:'closing'}).map(r=>r.id),['older']);
});

test('recommendations limit each venue in the first 24 positions and preserve deferred shows', () => {
  const score = (n, group='worth') => ({tier:2,importance_score:n,group});
  const crowded = Array.from({length:7},(_,i)=>row(`shared-${i}`,{venue:'同馆',recommendation:score(59-i)}));
  const other = Array.from({length:24},(_,i)=>row(`other-${i}`,{recommendation:score(40)}));
  const result = X.rank(C,[...crowded,...other],new Map(),{...filters,stage:'top'});
  assert.equal(result.slice(0,24).filter(r=>r.venue==='同馆').length,2);
  assert.equal(result.length,31);
  assert.equal(result.slice(24).filter(r=>r.venue==='同馆').length,5);
});

test('urgency and artist following affect order within a section and gallery stays separate', () => {
  const worth = row('later-show',{recommendation:{tier:2,group:'worth',importance_score:52}});
  const soon = row('closing-show',{end_date:'2026-11-26',recommendation:{tier:2,group:'worth',importance_score:45}});
  const minor = row('small-closes',{end_date:today,recommendation:{tier:1,group:'gallery',importance_score:20}});
  const artist = row('show-by-artist',{recommendation:{tier:1,group:'gallery',importance_score:20,artists:['森万里子']}});
  const result = X.rank(C,[worth,soon,minor,artist],new Map(),{...filters,stage:'top',preference:{followed_entities:['森万里子']}});
  assert.deepEqual(result.map(r=>r.id),['closing-show','later-show','show-by-artist','small-closes']);
  assert.equal(result[2].rankScore,26);
  assert.equal(result[3].rankScore,20);
});

test('a venue-verified date takes precedence over an equally scored directory listing', () => {
  const rec = {tier:2,group:'worth',importance_score:45};
  const slow = row('official',{official:true,recommendation:rec,end_date:'2027-01-16'});
  const early = row('unverified',{official:false,recommendation:rec,end_date:'2027-01-15'});
  assert.deepEqual(X.rank(C,[early,slow],new Map(),{...filters,stage:'top'}).map(r=>r.id), ['official','unverified']);
});

test('the full exhibition list can browse by closing and opening dates independently of the recommendation', () => {
  const soon = row('earliest-close',{end_date:'2026-11-26'});
  const importantShow = row('important',{recommendation:important});
  const later = row('later',{start_date:'2026-12-02',end_date:'2026-12-03',recommendation:important});
  const next = row('next',{start_date:'2026-11-29',end_date:'2027-01-01'});
  const items = [importantShow,later,next,soon];
  assert.deepEqual(X.rank(C,items,new Map(),{...filters,sort:'schedule'}).map(r=>r.id),
    ['earliest-close','important','next','later']);
  assert.deepEqual(X.rank(C,items,new Map(),{...filters,stage:'top',sort:'schedule'}).map(r=>r.id),
    ['important','earliest-close']);
});

test('programme priority wins and extra directory listings do not move an exhibition up', () => {
  const majorSurvey = row('survey',{start_date:'2026-09-01',recommendation:{tier:3,programme:4,support:1}});
  const majorShow = row('major',{recommendation:{tier:3,programme:3,support:3}});
  const recent = row('recent',{start_date:'2026-11-23',recommendation:{tier:1,programme:0,support:0}});
  const syndicated = row('syndicated',{recommendation:{tier:1,programme:0,support:3}});
  const ranked = X.rank(C,[syndicated,majorShow,recent,majorSurvey],new Map(),{...filters,stage:'top'});
  assert.deepEqual(ranked.map(r=>r.id),['survey','major','recent','syndicated']);
});

test('exhibition importance precedes programme labels, date confidence, preferences and opening dates', () => {
  const high = row('rare-loan',{start_date:'2026-09-01', date_conflict:true,
    recommendation:{tier:3,programme:3,support:0,importance_score:88}});
  const medium = row('archive-survey',{start_date:'2026-10-01',
    recommendation:{tier:3,programme:4,support:1,importance_score:78}});
  const lower = row('specialist-show',{start_date:'2026-11-20',
    recommendation:{tier:3,programme:4,support:3,importance_score:67}});
  const records = new Map([['specialist-show',{status:'want'}]]);
  const ranked = X.rank(C,[lower,medium,high],records,{...filters,stage:'top'});
  assert.deepEqual(ranked.map(r=>[r.id,r.importanceScore]),[['rare-loan',88],['archive-survey',78],['specialist-show',67]]);
});

test('one edition takes one recommendation spot and older personal records can still be opened', () => {
  const primary = row('primary',{duplicate_group:'primary'});
  const alias = row('alias',{duplicate_group:'primary'});
  const items = [alias,primary];
  assert.deepEqual(X.rank(C,items,new Map(),filters).map(r=>r.id),['primary']);
  const saved = new Map([['alias',{status:'want',favorite:true}]]);
  assert.deepEqual(X.rank(C,items,saved,{...filters,stage:'top'}).map(r=>r.id),['alias']);
  assert.deepEqual(X.rank(C,items,saved,{...filters,personal:'favorite'}).map(r=>r.id),['alias']);
  saved.set('alias',{status:'uninterested',favorite:true});
  assert.deepEqual(X.rank(C,items,saved,filters),[]);
  assert.deepEqual(X.rank(C,items,saved,{...filters,personal:'uninterested'}).map(r=>r.id),['alias']);
});

test('confirmed lectures leave exhibition lists and reminders while one-day exhibits remain eligible', () => {
  const dates = {start_date:today,end_date:today};
  const talk = row('talk',{...dates,related_event:'讲座'});
  const show = row('display',dates);
  const saved = new Map([['talk',{favorite:true}]]);
  for (const stage of ['all','top','closing']) {
    assert.deepEqual(X.rank(C,[talk,show],saved,{...filters,stage}).map(r=>r.id),['display']);
  }
  assert.deepEqual(X.rank(C,[talk,show],saved,{...filters,personal:'favorite'}).map(r=>r.id),['talk']);
});

test('hidden shows only appear in the dedicated view, including when favorited or otherwise recommended', () => {
  const venue_id = 'venue-' + 'a'.repeat(24);
  const hidden = row('regional-hidden',{venue_id,flags:['festival'],end_date:'2026-11-26'});
  const records = new Map([[hidden.id,{status:'uninterested',favorite:true}]]);
  const venues = new Map([[venue_id,{}]]);
  for (const options of [filters,{...filters,stage:'top'},{...filters,stage:'closing'},{...filters,query:hidden.id},
    {...filters,personal:'favorite'},{...filters,personal:'records'},{...filters,personal:'venues',venues}]) {
    assert.equal(X.rank(C,[hidden],records,options).length,0);
  }
  assert.equal(X.rank(C,[hidden],records,{...filters,personal:'uninterested'})[0].id,hidden.id);
});

test('followed venue promotes newly open and future exhibitions while preserving the general importance grades', () => {
  const venue_id = 'venue-' + 'b'.repeat(24), venues = new Map([[venue_id,{}]]);
  const older = row('older',{venue_id,start_date:'2026-10-01',recommendation:important});
  const newShow = row('new-show',{venue_id});
  const future = row('future',{venue_id,start_date:'2026-12-15'});
  const permanent = row('permanent',{venue_id,flags:['permanent']});
  const all = [older,newShow,future,permanent];
  const result = X.rank(C,all,new Map(),{...filters,personal:'venues',venues});
  assert.deepEqual(result.filter(r=>r.followedNew).map(r=>r.id),['new-show','future']);
  assert.ok(result.slice(0,2).every(r=>r.followedNew));
  assert.equal(X.rank(C,all,new Map(),{...filters,stage:'top',venues})[0].id,'older');
});

test('private backups retain independent favorite, rating and note fields and reject invalid values', () => {
  const value = { format:'culture-desk-exhibition-log-v1', records: [
    { id:'jp-ex-example', status:'visited', favorite:true, rating:4, note:'展厅里的装置', title:'艺术展' }
  ]};
  assert.deepEqual(X.parseLog(value).get('jp-ex-example'), value.records[0]);
  assert.equal(X.parseVenues(value).size,0);
  const venue = {id:'venue-'+'a'.repeat(24),name:'国立新美術館',place:'东京'};
  assert.deepEqual(X.parseVenues({...value,venues:[venue]}).get(venue.id),venue);
  assert.throws(()=>X.parseVenues({...value,venues:[venue,venue]}),/无效/);
  assert.throws(()=>X.parseLog({...value,records:[{...value.records[0],rating:6}]}), /无效/);
  assert.equal(C.parseRoute('#exhibitions').view,'exhibitions');
});

test('venue search handles Japanese, Chinese, English aliases and dormant museums', () => {
  const {directory,aliases} = X.venueIndex([
    {id:'mot',name:'東京都現代美術館',aliases:['Museum of Contemporary Art Tokyo'],legacy:['old-id']},
    {id:'other',name:'東京都美術館'}
  ]);
  assert.equal(aliases.get('old-id'),'mot');
  const venue=directory.get('mot');
  for (const query of ['东京都现代美术馆','東京都現代美術館','ＭＯＴ','contemporary tokyo','东京现代美术馆']) {
    assert.ok(X.venueMatches(venue,query),query);
    assert.ok(!X.venueMatches(directory.get('other'),query));
  }
  assert.equal(venue.contemporary,true);
  const matches=X.rank(C,[row('A',{venue_id:'mot'})],new Map(),{...filters,directory,query:'东京都现代美术馆'});
  assert.equal(matches.length,1);
});

test('a followed small gallery is independent of top 100 and includes the next opening', () => {
  const options={...filters,venues:new Map([['small',{}]])};
  const gallery={venue_id:'small',recommendation:{tier:1,group:'gallery',importance_score:2}};
  const others=Array.from({length:120},(_,i)=>row('other'+i,{recommendation:important}));
  const rows=[...others,row('next',{...gallery,start_date:'2026-12-03'}),
    row('short',{...gallery,end_date:'2026-11-26'}),row('old',{...gallery,end_date:'2026-11-22'}),
    row('new',{...gallery}),row('talk',{...gallery,related_event:'讲座'}),
    row('tentative',{...gallery,status:'tentative'}),row('cancelled',{...gallery,status:'cancelled'})];
  const feed=X.followFeed(C,rows,new Map(),options);
  assert.deepEqual(feed.map(x=>x.id),['short','next','new']);
  assert.deepEqual(X.venuePreview(feed).map(x=>x.id),['short']);
  assert.equal(feed[0].importanceScore,2);
  assert.equal(X.followFeed(C,rows,new Map(),{...options,prefecture:'26'}).length,0);
});

test('follow alerts skip hidden or visited editions, stale dates and uncertain dates', () => {
  const options={...filters,venues:new Map([['v',{}]])};
  const show=(id,extra)=>row(id,{venue_id:'v',...extra});
  const items=[show('first',{duplicate_group:'first'}),show('second',{duplicate_group:'first'}),
    show('gone',{duplicate_group:'gone'}),show('same',{duplicate_group:'gone'}),
    show('stale',{last_seen:'2026-10-10'}),show('conflict',{date_conflict:true}),
    show('normal',{start_date:'2026-10-11'}),show('future',{start_date:'2026-12-16'})];
  const feed=X.followFeed(C,items,new Map([['first',{status:'visited'}],['gone',{status:'uninterested'}]]),options);
  assert.equal(feed.length,4);
  assert.deepEqual(X.venuePreview(feed).map(x=>x.id),['future']);
});

test('same venue and date programme placeholders are combined, conflicting fair dates never trigger reminders', () => {
  const options={...filters,venues:new Map([['v',{}]])};
  const show=(id,name,end_date)=>row(id,{venue_id:'v',title_original:name,end_date});
  const items=[show('a','サンプライド財団との共催展','2026-12-05'),
    show('b','「サンプライド財団共催展 スペクトロシンセシスⅤ」','2026-12-05'),
    show('c','TOKYO ART BOOK FAIR 2026','2026-12-05'),show('d','「TOKYO ART BOOK FAIR #16」','2026-12-07')];
  const feed=X.followFeed(C,items,new Map(),options);
  assert.equal(feed.length,2);
  assert.deepEqual(X.venuePreview(feed).map(r=>r.id),['b']);
});
