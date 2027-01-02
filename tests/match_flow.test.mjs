import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import vm from 'node:vm'
const source = file => readFileSync(new URL('../client/dist/'+file, import.meta.url),'utf8')
const main = source('bundles/main-8dbfca2011e2.js')
test('warm a locked loadout once and only ack the final list', async () => {
  const requests=[], frames=[]
  class Gate extends EventTarget {
    readyState=1
    send(bytes){frames.push(JSON.parse(new TextDecoder().decode(bytes.slice(10))))}
    notify(payload){
      const data=new TextEncoder().encode(JSON.stringify({room:{room_id:42},...payload}))
      const frame=new Uint8Array(data.length+10), view=new DataView(frame.buffer)
      view.setUint16(0,frame.length,true)
      view.setUint16(2,60007,true)
      view.setUint16(8,data.length,true)
      frame.set(data,10)
      this.dispatchEvent(new MessageEvent('message',{data:frame.buffer}))
    }
  }
  const window={WebSocket:Gate}
  const fetch=async url=>{
    requests.push(url)
    return {ok:true,json:async()=>({assets:{a:{u:'/rez/a'},b:{u:'/rez/b'}}}),arrayBuffer:async()=>new ArrayBuffer(8)}
  }
  vm.runInNewContext(source('entry/asset-readiness.js'), {window,fetch,performance,location:{pathname:'/'},
    ArrayBuffer,Uint8Array,DataView,TextDecoder,TextEncoder,setTimeout,clearTimeout,AbortController,console})
  const ws=new window.WebSocket('ws://test/?role=GATE')
  const warmup={manifest:'m',config:'c',groups:{tank:['a']}}
  const wait=()=>new Promise(done=>setTimeout(done,20))
  ws.notify({warmup})
  ws.notify({warmup})
  await wait()
  assert.equal(requests.filter(url=>url==='/rez/a').length,1)
  assert.equal(frames.length,0)
  ws.notify({assets:{...warmup,phase:'preparing',config:'final',groups:{tank:['a','b']}}})
  await wait()
  assert.ok(requests.includes('/rez/b'))
  assert.equal(frames.at(-1).action,'battle_ready')
  assert.equal(frames.at(-1).ready,true)
  assert.ok(frames.some(f=>f.action==='asset_progress'))
})
test('scene reuses files the waiting room downloaded, effects never hold the ack', async () => {
  class Gate extends EventTarget { readyState=1; frames=[]; send(b){this.frames.push(JSON.parse(new TextDecoder().decode(b.slice(10))))}
    notify(p){const d=new TextEncoder().encode(JSON.stringify({room:{room_id:1},...p})),f=new Uint8Array(d.length+10),v=new DataView(f.buffer)
      v.setUint16(0,f.length,true);v.setUint16(2,60007,true);v.setUint16(8,d.length,true);f.set(d,10);this.dispatchEvent(new MessageEvent('message',{data:f.buffer}))}}
  const window={WebSocket:Gate}, sha='a'.repeat(64), base='https://cdn.test', requests=[]
  const lost='b'.repeat(64), fx='c'.repeat(64), object=id=>base+'/objects/'+id.slice(0,2)+'/'+id
  const files={n:{u:'/rez/a.png',s:sha},lost:{u:'/rez/lost.png',s:lost},fx:{u:'/html5/assets/custom/zoro/x.webp',s:fx}}
  const fetch=async url=>{requests.push(url)
    if(url===object(lost)) throw new Error('CDN down')
    return {ok:true,json:async()=>({assets:files}),arrayBuffer:async()=>new ArrayBuffer(8)}}
  vm.runInNewContext(source('entry/asset-readiness.js'), {window,fetch,performance,URL,location:{pathname:'/vie/html5/',href:'https://game.test/vie/html5/'},
    ArrayBuffer,Uint8Array,DataView,TextDecoder,TextEncoder,setTimeout,clearTimeout,AbortController,console})
  const ws=new window.WebSocket('ws://test/?role=GATE'), wait=()=>new Promise(done=>setTimeout(done,30))
  const assets={manifest:'m',config:'c',base,groups:{tank:['fx','n','lost']}}
  assert.equal(window.__bbAssetReady('/vie/rez/a.png?v='+sha),'')
  ws.notify({assets:{...assets,phase:'preparing'}})
  await wait()
  assert.equal(ws.frames.at(-1).ready,true)
  assert.ok(!requests.some(url=>url===object(fx)||url.includes('/custom/')))
  assert.equal(window.__bbAssetReady('/vie/rez/a.png?v='+sha),object(sha))
  assert.equal(window.__bbAssetReady('/vie/rez/lost.png?v='+lost),'/vie/rez/lost.png?v='+lost)
  ws.notify({warmup:{...assets,config:'w'}})
  await wait()
  assert.ok(requests.indexOf(object(fx))>requests.lastIndexOf(object(sha)))
  assert.equal(window.__bbAssetReady('https://game.test/vie/html5/assets/custom/zoro/x.webp?v='+fx),object(fx))
})
test('measured loading cannot show 100 until scene acknowledgement',()=>{
  const src=main.slice(main.indexOf('function bbMatchPercent('),main.indexOf('function yh('))
  const percent=vm.runInNewContext(src+';bbLoadPercent')
  assert.equal(percent({stage:'assets',completed:1,total:2}),60)
  assert.equal(percent({stage:'graphics',completed:1,total:2}),94)
  assert.equal(percent({stage:'waiting-server'}),99)
  assert.equal(percent({stage:'ready'}),100)
  const match=vm.runInNewContext(src+';bbMatchPercent')
  assert.equal(match([100,30,50]),60)
  assert.equal(match([]),0)
})

test('selection lists inactive and unowned skins without granting them',()=>{
  const registry=source('bundles/ui_asset_registry-934f8b9bc9f2.js')
  const list=vm.runInNewContext(registry.slice(registry.indexOf('function Sh('),registry.indexOf('function P0('))+';Sh',{$o:()=>[],Ee:name=>name})
  const skin={tankId:12,itemId:14,externalId:99,ready:true}
  const catalog={items:{14:{name:'Test',reuse:{iReuseF:1}}},skins:[skin]}
  const options={skinCandidates:{12:[skin]},showAllSkins:true}
  const rows=list(catalog,{}, {tankId:12}, options)
  assert.equal(rows.length,1)
  assert.equal(rows[0].owned,false)
  assert.equal(rows[0].usable,false)
  assert.equal(list(catalog,{}, {tankId:12},{showAllSkins:true})[0].externalId,99)
})
test('exact slot, including zero, survives native room command serialization',()=>{
 const src=main.slice(main.indexOf('function lc('),main.indexOf('function hc('))
 const encode=vm.runInNewContext(src+';lc',{oa:['team'],lt:Boolean,Ee:Boolean,ae:assert.ok,ge:(id,obj)=>obj,ra:60006,cn:Boolean,Fe:Boolean,ce:Number.isInteger,D:class{string(s){return {finish:()=>JSON.parse(s)}}}})
 assert.equal(encode('team','q',{camp:1,slot:0,revision:2,account_id:5}).slot,0)
})
test('no way back to the lobby from tank selection when other people play', async () => {
  const cut=(from,to)=>main.slice(main.indexOf(from),main.indexOf(to,main.indexOf(from)))
  const client=vm.runInNewContext('({'+cut('playsWithPeople(){','canLeaveBotBattle(){')+','+cut('async leaveRoom(){','class Uc ').replace(/\}$/,'')+'})')
  const sent=[]
  client.action=async name=>{sent.push(name)}
  client.state={play:{phase:'selecting'},multiplayer:{room:{human_count:2}}}
  assert.equal(client.playsWithPeople(),true)
  await assert.rejects(client.leaveRoom(),/người chơi khác/)
  assert.deepEqual(sent,[])
  client.state.multiplayer.room.human_count=1
  assert.equal(client.playsWithPeople(),false)
  await client.leaveRoom()
  assert.deepEqual(sent,['leave'])
  assert.ok(main.includes('this.cancel.hidden=this.client.playsWithPeople()'))
})
