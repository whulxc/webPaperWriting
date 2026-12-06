/** Local MCP Apps thread-panel fixture; renders exact captured PDFs in Chromium.
 * --fixture ABS_REAL_CHUNK_RECORDS --selection ABS_PREVIEW_SELECTION
 * --view ABS_ASSEMBLED_RESOURCE_HTML --output ABS_NEW_DIR --executable ABS_CHROME
 * This fixture is not a ChatGPT host or a native/default PDF viewer.
 */
const fs=require('node:fs'),path=require('node:path'),http=require('node:http');
const assert=require('node:assert/strict'),crypto=require('node:crypto');
const {chromium}=require('playwright');
function option(key){const index=process.argv.indexOf('--'+key);const value=process.argv[index+1];if(index<0||!path.isAbsolute(value))throw Error('Absolute --'+key+' required');return value;}
const fixture=option('fixture'),output=option('output'),view=fs.readFileSync(option('view'));
const selection=JSON.parse(fs.readFileSync(option('selection')));
assert.equal(selection.schema,'paper-studio.pdf-preview.v1');fs.mkdirSync(output,{recursive:false});
const requests=[],errors=[],downloads=[],renders=[],network=[],contexts=[],warnings=[];
const host=`<!doctype html><meta charset="utf-8"><title>Local thread PDF preview fixture</title>
<style>body{margin:0}iframe{width:960px;height:1600px;border:1px solid #abb}</style>
<iframe id="app" src="/view"></iframe><script>
window.__changed=false;window.__unsupported=location.pathname==='/unsupported';window.__corrupt=location.pathname==='/corrupt';
window.addEventListener('message',async event=>{const target=document.querySelector('iframe').contentWindow;if(event.source!==target||event.origin!==location.origin)return;const q=event.data;if(q?.jsonrpc!=='2.0')return;function reply(result){target.postMessage({jsonrpc:'2.0',id:q.id,result},location.origin);}
if(q.method==='ui/initialize'){reply({protocolVersion:'2026-01-26',hostInfo:{name:'Local standard-shape test host',version:'1'},hostCapabilities:window.__unsupported?{}:{serverTools:{}},hostContext:{displayMode:'fullscreen'}});const r=await fetch('/selection');target.postMessage({jsonrpc:'2.0',method:'ui/notifications/tool-result',params:{structuredContent:await r.json()}},location.origin);}
else if(q.method==='tools/call'){const r=await fetch('/tool',{method:'POST',body:JSON.stringify({changed:window.__changed,corrupt:window.__corrupt,...q.params})});reply(await r.json());}
});</script>`;
const server=http.createServer(async(req,res)=>{try{
  if(req.url==='/view'){res.setHeader('Content-Type','text/html;charset=utf-8');res.end(view);return;}
  if(req.url==='/selection'){res.setHeader('Content-Type','application/json');res.end(JSON.stringify(selection));return;}
  if(req.url!=='/tool'){res.setHeader('Content-Type','text/html;charset=utf-8');res.end(host);return;}
  let raw='';for await(const chunk of req){raw+=chunk;if(raw.length>16384)throw Error('Request budget');}
  const call=JSON.parse(raw),args=call.arguments;
  if(call.name==='paper_pdf_preview'){if(Object.keys(selection.preview_request??{}).length&&Object.keys(args).length===0){res.end(JSON.stringify({isError:true}));return;}assert.deepEqual(args,selection.preview_request??{});const current=structuredClone(selection);if(call.changed)current.config_revision='f'.repeat(64);contexts.push(current.config_revision);res.setHeader('Content-Type','application/json');res.end(JSON.stringify({isError:false,structuredContent:current}));return;}
  assert.equal(call.name,'paper_build_artifact');assert.equal(args.action,'chunk');
  assert.equal(args.project_id,selection.project_id);assert.equal(args.expected_config_revision,selection.config_revision);
  const language=Object.keys(selection.files).find(lang=>selection.files[lang].build_id===args.build_id);assert.ok(language);
  const file=selection.files[language];assert.equal(args.path,file.path);assert.equal(args.length,Math.min(262144,file.bytes-args.offset));
  requests.push({language,offset:args.offset,length:args.length});
  let captured=JSON.parse(fs.readFileSync(path.join(fixture,language+'-'+args.offset+'.json')));
  const result=captured.result??captured.structuredContent;assert.equal(result.build_id,args.build_id);assert.equal(result.offset,args.offset);
  if(call.corrupt)result.chunk_sha256='0'.repeat(64);
  res.setHeader('Content-Type','application/json');res.end(JSON.stringify({isError:false,structuredContent:result}));
}catch(error){errors.push(String(error));res.statusCode=500;res.end(JSON.stringify({isError:true}));}});
async function main(){await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const browser=await chromium.launch({executablePath:option('executable'),headless:true,args:['--no-sandbox']});
 const context=await browser.newContext({viewport:{width:1100,height:1700},acceptDownloads:true});
 const page=await context.newPage();page.on('pageerror',error=>errors.push(String(error)));page.on('download',item=>downloads.push(item.suggestedFilename()));
 page.on('console',message=>{if(['warning','error'].includes(message.type()))warnings.push(message.text());});
 page.on('request',request=>{const url=request.url();network.push(url);assert.ok(url.startsWith('http://127.0.0.1:')||url.startsWith('blob:'),'No external PDF or script URL');});
 try{await page.goto('http://127.0.0.1:'+server.address().port);const frame=page.frameLocator('#app');const languages=['zh','en'].filter(lang=>selection.files[lang]);await frame.getByRole('button',{name:languages[0]==='zh'?'中文版 PDF':'英文版 PDF',exact:true}).waitFor();
  for(const language of languages){
   if(selection.source_type==='completed_build')await frame.getByRole('status').filter({hasText:'原始 PDF 已核验'}).waitFor({timeout:120000});
   await frame.getByRole('button',{name:language==='zh'?'中文版 PDF':'英文版 PDF',exact:true}).click();
   for(const number of [...new Set([1,Math.min(3,selection.files[language].pages)])]){
    if(number!==1){await frame.getByRole('spinbutton',{name:'页码'}).fill(String(number));await frame.getByRole('spinbutton',{name:'页码'}).press('Tab');}
    const canvas=frame.locator('canvas[data-language="'+language+'"][data-page="'+number+'"]');await canvas.waitFor({state:'visible',timeout:120000});
    await frame.getByRole('status').filter({hasText:'第 '+number+' / '+selection.files[language].pages+' 页'}).waitFor({timeout:120000});
    const pixels=await canvas.evaluate(canvas=>{const image=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height);let ink=0,titleInk=0;for(let i=0;i<image.data.length;i+=4)if(image.data[i]<220||image.data[i+1]<220||image.data[i+2]<220){ink++;const y=Math.floor(i/4/canvas.width);if(y>30&&y<170)titleInk++;}return{width:canvas.width,height:canvas.height,ink,titleInk,sha256:canvas.dataset.sha256};});
    assert.equal(pixels.sha256,selection.files[language].sha256);assert.ok(pixels.width>800&&pixels.height>1000&&pixels.ink>10000);
    const png=path.join(output,language+'-page-'+number+'.png');await canvas.screenshot({path:png});
    renders.push({language,page:number,...pixels,png,png_sha256:crypto.createHash('sha256').update(fs.readFileSync(png)).digest('hex')});
    if(language==='zh'&&number===1)assert.ok(pixels.titleInk>1000,'Chinese title/body glyphs must actually render; nonempty canvas alone is insufficient');
   }
  }
  await page.screenshot({path:path.join(output,'thread-panel.png'),fullPage:true});
  await page.evaluate(()=>{window.__changed=true;});await frame.getByRole('button',{name:'放大',exact:true}).click();
  await frame.getByRole('status').filter({hasText:'项目绑定或所选稿件已变化'}).waitFor();assert.equal(await frame.locator('canvas').isVisible(),false);
  assert.equal(await frame.getByRole('button',{name:languages[0]==='zh'?'中文版 PDF':'英文版 PDF',exact:true}).isEnabled(),false);
  assert.equal(downloads.length,0);assert.deepEqual(errors,[]);assert.equal(requests.length,Object.values(selection.files).reduce((total,file)=>total+Math.ceil(file.bytes/262144),0));
  const unsupported=await context.newPage();await unsupported.goto('http://127.0.0.1:'+server.address().port+'/unsupported');const missing=unsupported.frameLocator('#app');await missing.getByRole('status').filter({hasText:'当前宿主未提供侧栏工具桥接'}).waitFor();assert.equal(await missing.locator('canvas').isVisible(),false);assert.equal(await missing.getByRole('button',{name:'中文版 PDF',exact:true}).isEnabled(),false);await unsupported.close();
  const corrupt=await context.newPage();await corrupt.goto('http://127.0.0.1:'+server.address().port+'/corrupt');const broken=corrupt.frameLocator('#app');if(selection.source_type!=='completed_build')await broken.getByRole('button',{name:languages[0]==='zh'?'中文版 PDF':'英文版 PDF',exact:true}).click();await broken.getByRole('status').filter({hasText:'分片校验失败'}).waitFor();assert.equal(await broken.locator('canvas').isVisible(),false);await corrupt.close();
  return{schema:'paper-studio.thread-preview-browser.v1',status:'passed',browser:await browser.version(),host:'local MCP Apps thread postMessage fixture',actual_chatgpt_host:false,default_native_pdf_preview:false,renderer:'bundled PDF.js 6.5.438 canvas of exact original PDF bytes',selection,renders,requests,contexts,downloads,network,errors,warnings,binding_change_clears_page:true,unsupported_host_shows_capability_gap:true,corrupt_chunk_never_displayed:true};
 }finally{await context.close();await browser.close();}}
main().then(report=>{fs.writeFileSync(path.join(output,'report.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify({status:report.status,report:path.join(output,'report.json'),pages:renders.length}));}).catch(error=>{fs.writeFileSync(path.join(output,'report.json'),JSON.stringify({status:'failed',error:String(error),stack:error.stack,renders,requests,contexts,downloads,errors,warnings,actual_chatgpt_host:false},null,2)+'\n');console.error(error);process.exitCode=1;}).finally(()=>server.close());
