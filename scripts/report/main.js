"use strict";
const $ = id => document.getElementById(id);
const D = JSON.parse($("payload").textContent);
const C = D.systems, P = D.physical, L = D.layouts;
const names = ["original", "nowake", "shared", "pipe", "fast"];
const units = ["original", "shared", "pipe", "fast"];
const esc = s => String(s).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");
const fmt = (x,n=3) => Number(x).toFixed(n);
const plus = n => `<span class="${n < 0 ? "bad":"good"}">${n >= 0 ? "+" : ""}${fmt(n,1)}</span>`;
const ratio = n => `<strong class="${n < 1 ? "bad":""}">${fmt(n)}×</strong>`;
const link = (path,title) => `<a href="../reference-results/optimized/${esc(path)}">${esc(title)}</a>`;
const note = s => `<p class="note">${s}</p>`;
const total = a => a.reduce((x,y)=>x+y,0);
const put = (id, html) => { $(id).innerHTML=html; };
let arch = "fast", bench = "raw", shape = 2, layout = "quiet-1";
function table(headers,rows,highlight=-1) {
  const td = (v,i) => i ? `<td>${v}</td>` : `<th scope="row">${v}</th>`;
  return `<div class="scroll"><table><thead><tr>${headers.map(v=>`<th scope="col">${v}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r,i)=>`<tr class="${highlight===i?"focus":""}">${r.map(td).join("")}</tr>`).join("")}</tbody></table></div>`;
}
function buttons(id,options,value,change) {
  for (const [v,label] of options) {
    const b=document.createElement("button");
    b.type="button"; b.textContent=label;
    b.setAttribute("aria-pressed",v===value);
    b.addEventListener("click",()=>{
      for(const item of $(id).children) item.setAttribute("aria-pressed",item===b);
      change(v);
    });
    $(id).append(b);
  }
}
function bars(values, color, digits=0) {
  const max=Math.max(...values.map(r=>r[1]));
  return '<div class="barlist">'+values.map(([label,n])=>
    `<div class="bar ${color(label)}"><span>${esc(label)}</span><div class="rail"><span style="width:${100*n/max}%"></span></div><span>${fmt(n,digits)}</span></div>`
  ).join("")+"</div>";
}
function overview() {
  const c=C[arch], key=bench, cur=c[key], old=C.original[key];
  const intro={fast:"双端口单拍 Booth，两个向量 ALU 都可接受八项点积。",
    pipe:"单端口两拍 Booth，在压缩树内部插入 66 位寄存器。",
    shared:"单端口两拍，八项点积与其他向量乘法共用通用 MAC。",
    nowake:"算法与 fast 一致，撤去新增的向量提前唤醒和对应旁路。"};
  put("overview",intro[arch]+`在${key==="raw"?"单条反馈链":"八条交错链"}上，相同程序的原版为 ${fmt(old.slope_custom_median)}，当前为 ${fmt(cur.slope_custom_median)} 周期/次，原版与当前版的周期比为 ${ratio(old.slope_custom_median/cur.slope_custom_median)}。`);
  put("architectures",bars(names.map(n=>[n,C[n][key].slope_custom_median]),n=>n===arch?"good":"",3));
  put("sweep",table(["独立链","原版 dot","当前 dot","当前 add"],c.sweep.map((s,i)=>
    [s.chains, fmt(C.original.sweep[i].dot.median),fmt(s.dot.median),fmt(s.add.median)])));
  const tasks=[["八项 · RAW",c.raw],["八项 · 八链",c.stream],["半字 · RAW",c.wide],["累加 · RAW",c.acc]];
  put("paired",table(["操作","RVV 周期/次","自定义周期/次","配对中位数","七组比值范围"],
    tasks.map(([name,t])=>{
      const all=t.paired_slopes.map(p=>p.speedup);
      return [name,fmt(t.slope_base_median),fmt(t.slope_custom_median),ratio(t.slope_speedup_median),
              fmt(Math.min(...all))+" – "+fmt(Math.max(...all))];
    })));
  put("samples",table(["样本",...tasks.map(r=>r[0]+" · RVV / 自定义")],
    c.raw.paired_slopes.map((p,i)=>[p.sample,...tasks.map(([,t])=>{
      const v=t.paired_slopes[i];return fmt(v.base_cycles_per_dot)+" / "+fmt(v.custom_cycles_per_dot);
    })]))+`<p class="refs">${link(arch+"/metrics.json","完整记录")}${link("original/metrics.json","原提交")}</p>`);
}
function application() {
  const c=C[arch], g=c.gemv[shape], a=c.digits;
  function chart(items,base,dot,ratios,digits) {
    function desc(k) {
      const r=ratios(k);
      return `${esc(k)} ${ratio(r.paired_median)} · ${r.wins}/${digits?20:7} 胜`;
    }
    const acc=digits?"acc":"acc4";
    return bars(Object.entries(items).map(([k,v])=>[k,v.median]),
      k=>k===base?"base":k===dot||k===acc?"good":"",digits?1:0)
      +note(`相对 ${esc(base)}，${desc(dot)}，${desc(acc)}。`)
      +`<details><summary>周期分布与指令数</summary>${table(["内核","最少","中位数","最多","退休指令"+(digits?"中位数":"")],
        Object.entries(items).map(([k,v])=>[esc(k),v.minimum,v.median,v.maximum,v.instret??v.median_instret]))}</details>`;
  }
  put("gemv",chart(g.kernels,g.best_rvv,g.best_dot,k=>g.ratios[g.best_rvv+"_over_"+k],false));
  put("accuracy",`模型正确率 <strong>${fmt(a.correct*100/a.test_images,2)}%</strong>　${a.correct} / ${a.test_images}`);
  put("inference",chart(a.costs,a.best_rvv,"dot",k=>a.ratios[k],true));
  put("images",table(["图号","标签","预测",...Object.keys(a.costs).map(esc)],Array.from({length:a.rtl_samples},(_,i)=>{
    const rows=c.images.filter(r=>r[0]===i).sort((x,y)=>x[1]-y[1]), [,,,label,pred]=rows[0];
    return [i,label,label===pred?pred:`<span class="bad">${pred}</span>`,...rows.map(r=>r[2])];
  })));
  put("appLinks",link(arch+"/gemv.csv","矩阵原始计数")+link(arch+"/digits/timing.csv","推理原始计数")+
    '<a href="../examples/digits/README.md">模型与量化</a>');
}
const corners=[["nangate45","TT","routed","Nangate45 · 布线后"],["nangate45","TT","mapped","Nangate45 · 映射"],
  ...["TT","SS","FF"].map(k=>["asap7",k,"mapped","ASAP7 · "+k+" 映射"])];
function timing(key,n,corner=0) {
  const [platform,pvt,stage]=corners[corner];
  return P[key].timing.find(r=>r.design===n && r.platform===platform && r.corner===pvt && r.stage===stage);
}
const power=(key,n,mode)=>P[key].power.find(r=>r.design===n && r.mode===mode);
const area=r=>r.routed_um2??r.mapped_um2;
const highlight={fast:"quiet-1",pipe:"gated-2",shared:"shared-2",nowake:"quiet-1"};
const slackHeaders=["建立 ps","保持 ps","TNS ps","电气违例"];
const slacks=r=>[plus(r.setup_ps),plus(r.hold_ps),fmt(r.tns_ps,1),r.slew_cap_violations];
function physical() {
  const k=+$("corner").value, routed=k===0;
  const candidates=P.slice.timing.filter(r=>r.stage==="routed").map(r=>r.design);
  const rows=candidates.map(n=>timing("slice",n,k));
  const watts=["full","quarter","idle"];
  put("sliceTable",table(["设计","FF","面积 µm²",...slackHeaders,...(routed?["满载 mW","¼ 负载","空闲 mW"]:[])],
    rows.map(r=>[esc(r.design),r.flops,fmt(area(r),routed?0:2),...slacks(r),
      ...(routed?watts.map(m=>fmt(power("slice",r.design,m).total_mw)):[])]),candidates.indexOf(highlight[arch])));
  put("cornerNote",`周期 ${rows[0].period_ps} ps，${rows.filter(r=>r.met).length} / ${rows.length} 同时满足时序及转换时间、电容约束。高亮行对应所选架构的专用切片或定模式复用实验。${routed?"所有切片详细路由 DRC 为零。三种功耗均为 2.5 ns，空闲时输入仍翻转。":"映射阶段没有实际布线负载，不能替代布线后分析。"}`);
  const mode=$("traffic").value, fu=[];
  put("units",table(["配置","2 ALU + 1 MAC · µm²","最差建立 ps","最差保持 ps","活动单元","mW","pJ / 发射"],
    units.map(u=>{
      const r=["VIAluFix","VIMacU"].map(n=>timing(u,n,k));
      for(const t of r)fu.push([u+" · "+t.design,fmt(area(t),routed?0:2),...slacks(t),t.drc??"—"]);
      const p=routed?P[u].power.find(t=>t.mode===mode):null;
      return [u,fmt(2*area(r[0])+area(r[1]),routed?0:2),plus(Math.min(...r.map(t=>t.setup_ps))),
        plus(Math.min(...r.map(t=>t.hold_ps))),p?.design??"—",p?fmt(p.total_mw):"—",p?fmt(p.pj_per_issue):"—"];
    }),units.indexOf(arch)));
  $("traffic").disabled=!routed;
  put("unitNote",`${corners[k][3]}，目标周期 ${timing("fast","VIMacU",k).period_ps} ps。面积为两个 ALU 和一个 MAC 的单元面积之和。${routed?"功耗只计执行该操作的一个单元，按 4 ns 满载，横线表示未实现该操作。":"此阶段不报告功耗。"} nowake 未单独做执行单元布线。`);
  put("detail",table(["单元","面积 µm²",...slackHeaders,"DRC"],fu));
  put("mac",table(["版本","FF","面积 µm²","输入 ps","内部 ps","输出 ps","复位移除 ps"],
    D.mac.map(r=>[r.design==="original"?"原结构":"重排后",r.flops,fmt(r.mapped_um2,1),plus(r.input_setup_ps),
      plus(r.internal_setup_ps),plus(r.output_setup_ps),plus(r.removal_ps)])));
  put("network",table(["配置","旁路网络","向量调度器","合计面积","合计 FF"],names.map(n=>{
    const rows=C[n].network;
    return [n,...["BypassNetwork","Scheduler_2"].map(t=>fmt(rows.find(r=>r.top===t).mapped_um2,1)),
      fmt(total(rows.map(r=>r.mapped_um2)),1),total(rows.map(r=>r.flops))];
  }),names.indexOf(arch)));
  put("networkRoute",table(["布线对象","面积 µm²",...slackHeaders,"DRC"],
    D.network_route.map(r=>[esc(r.top),area(r),...slacks(r),r.drc])));
  const groups={byte:"八项结果",products:"乘积",all:"全部返回",mac_in:"MAC 首级",mac_product:"MAC 次级",booth_in:"Booth 首级",booth_add:"Booth 次级"};
  put("feedback",C[arch].feedback.length?
    table(["组","生产 → 接收","起点 → 终点","整体建立 ps","整体保持 ps","分层建立 ps","分层保持 ps"],
      C[arch].feedback.map((r,i)=>[groups[r.group],r.producer+" → "+r.consumer,r.launch_bits+" → "+r.capture_bits,plus(r.setup_ps),plus(r.hold_ps),plus(C[arch].partition[i].setup_ps),plus(C[arch].partition[i].hold_ps)]))
    +`<small>Nangate45 映射级，3.25 ns。13、15 是两个父执行单元编号。整体映射在父级中展开功能单元，分层映射直接接入用来布线的 ALU 和 MAC 门级网表。两组边界与约束相同。${link(arch+"/feedback/summary.csv","整体映射起止点")}　${link(arch+"/partition/summary.csv","分层映射起止点")}</small>`:
    "<p>该配置未启用新增返回通路。</p>");
}

function verification() {
  const c=C[arch], r=c.events.redirect.counts, t=c.events.latency;
  put("redirect",table(["事件","条数"],[["ROB 分配",r.allocated],["发射前取消",r.cancel_before_issue??0],
    ["执行中冲刷",r.cancel_in_flight??0],["已写回未提交",r.speculative_wb??0],["最终提交",r.retired]]));
  const src=t.chain_sources;
  put("intervals",table(["依赖发射间隔","次数"],Object.entries(t.dependent_intervals).map(([n,k])=>[esc(n)+" 拍",k]))
    +note(`中位数 ${t.median_interval} 拍。跨端口 ${src.cross??0} 次，同端口 ${src.local??0} 次，寄存器堆 ${src.regfile??0} 次。`)
    +"<small>只取最终提交、属于同一 RAW 计时窗口的相邻点积。此处统计和重定向测试分别来自不同镜像。</small>");
  const a=c.events.existing.vadd;
  put("wave",note(`ExeUnit_${a.port} 在第 ${a.issue} 拍接收，第 ${a.writeback} 拍输出。ROB ${a.rob}，物理目的 ${a.pdest}。`)
    +table(["上升沿",...c.wave.map(row=>row[0])],["输入 valid","输入 ready","输入 ROB","输入 pdest","输出 valid","输出 ready","输出 ROB","输出 pdest"].map((label,i)=>
      [label,...c.wave.map(row=>(row[0]===(i<4?a.issue:a.writeback))?`<strong>${row[i+1]}</strong>`:row[i+1])]))
    +`<code>A　${esc(a.a)}<br>B　${esc(a.b)}<br>Y　${esc(a.result)}</code><p class="refs">${link(arch+"/events/existing/vadd.vcd","下载 VCD")}${link(arch+"/events/manifest.json","事件汇总")}</p>`);
  put("evidence",`<p class="note">每个优化配置运行 11 个整核镜像，包含 1,224 项功能对比、20 项非法域检查、792 项半字、924 项累加、132 项混合用例与 1,323 次矩阵逐行比较。原提交另跑三个相同计时镜像。</p>
    <p>14 个切片共 ${P.slice.states} 位状态通过布线前后 SAT 等价检查。通用 MAC 对同一有效事务展开两拍，比对全部 200 位输出。</p>
    <p class="refs">${link(arch+"/run-all.json","整核记录")}${link(arch+"/contract.log","异常日志")}${link(arch+"/proof/manifest.json","算术证明")}${link("fast/mac-proof/manifest.json","MAC 等价")}</p>`);
}
const css = key=>getComputedStyle(document.documentElement).getPropertyValue("--"+key).trim();
let points=[];
function draw() {
  const canvas=$("die"),ctx=canvas.getContext("2d"),d=L[layout];
  const px=canvas.clientWidth;
  if (!px) return;
  const dpi=window.devicePixelRatio||1;
  canvas.width=canvas.height=Math.round(px*dpi);
  ctx.scale(dpi,dpi);
  const i=+$("step").value, [w,h]=d.die, z=+$("zoom").value;
  const size=px-16, s=size*z/Math.max(w,h), [x,y]=d.pins[i];
  const offset=(v,length)=>Math.min(8,Math.max(px-8-length*s,px/2-v*s));
  const ox=offset(x,w),oy=offset(h-y,h), X=v=>ox+s*v, Y=v=>oy+s*(h-v);
  ctx.fillStyle=css("die"); ctx.fillRect(0,0,px,px);
  for(const [kind,coords] of Object.entries(d.sites)){
    ctx.fillStyle=css(kind);
    for(let j=0;j<coords.length;j+=3){
      ctx.fillRect(X(coords[j]*380),Y((coords[j+1]+1)*2800),coords[j+2]*380*s-0.18,2800*s-0.28);
    }
  }
  points=d.pins.map(p=>[X(p[0]),Y(p[1])]);
  if(!$("showPath").checked)return;
  d.wires.forEach((wire,j)=>{
    ctx.lineWidth=i===j?2.6:1.15;
    ctx.strokeStyle=i===j?"#fff":css("path");
    ctx.beginPath();
    for(let a=0;a<wire.length;a+=5){
      ctx.moveTo(X(wire[a+1]),Y(wire[a+2]));
      ctx.lineTo(X(wire[a+3]),Y(wire[a+4]));
    }
    ctx.stroke();
  });
  for(const [a,b] of points){
    ctx.beginPath();ctx.fillStyle=css("path");ctx.arc(a,b,2,0,Math.PI*2);ctx.fill();
  }
  ctx.beginPath();ctx.arc(X(x),Y(y),6,0,Math.PI*2);
  ctx.fillStyle=css("die");ctx.fill();ctx.strokeStyle="#fff";ctx.lineWidth=2;ctx.stroke();
}
function node() {
  const d=L[layout],i=+$("step").value,[pin,cell,delay,arrival]=d.path[i];
  $("point").value=(i+1)+" / "+d.path.length;
  put("node",`${esc(pin)}　${esc(cell)}<br>增量 ${fmt(delay,2)} ps　到达 ${fmt(arrival,2)} ps<br>后继网络　${esc(d.nets[i]??"路径终点")}`);
  draw();
}
function floorplan() {
  const d=L[layout],t=timing("slice",layout);
  $("part").textContent=layout+" · "+fmt(d.die[0]/2000,1)+" × "+fmt(d.die[1]/2000,1)+" µm";
  $("step").max=d.path.length-1;
  $("step").value=d.path.map(r=>r[2]).indexOf(Math.max(...d.path.map(r=>r[2])));
  $("zoom").value=1;
  put("geometry",table(["单元面积","建立 ps","保持 ps"],[[area(t)+" µm²",plus(t.setup_ps),plus(t.hold_ps)]])+
    `<small>${t.flops} 个触发器 · 总线长 ${fmt(t.wire_um/1000,2)} mm · DRC ${t.drc}</small>`);
  put("layoutLinks",link("physical/slice/route/"+layout+"/nangate45/routed-TT.sta","原始路径")+
    link("physical/slice/layout/"+layout+".json","布局坐标"));
  node();
}
$("die").addEventListener("click",event=>{
  const rect=$("die").getBoundingClientRect();
  const distances=points.map(([x,y])=>Math.hypot(event.clientX-rect.left-x,event.clientY-rect.top-y));
  $("step").value=distances.indexOf(Math.min(...distances));$("showPath").checked=true;node();
});
$("step").oninput=()=>{$("showPath").checked=true;node();};
$("zoom").oninput=draw;
$("showPath").onchange=draw;
new ResizeObserver(draw).observe($("die"));
buttons("bench",[["raw","单链 RAW"],["stream","八条独立链"]],bench,v=>{bench=v;overview();});
buttons("shapes",C.fast.gemv.map((g,i)=>[i,g.rows+" × "+g.cols]),shape,v=>{shape=v;application();});
buttons("floorplans",["tree-1","quiet-1","gated-2","shared-2"].map(v=>[v,v]),layout,v=>{layout=v;floorplan();});
corners.forEach((r,i)=>$("corner").add(new Option(r[3],i)));
$("corner").onchange=physical;
$("traffic").onchange=physical;
$("checksum").textContent=D.index;
function update(){
  arch=$("arch").value;
  for(const tag of document.querySelectorAll(".selected"))tag.textContent=arch;
  const c=C[arch],g=c.gemv[2];
  const stats=[
    [fmt(c.raw.slope_custom_median,2),arch+" · 单链周期/次"],
    [fmt(c.stream.slope_custom_median),arch+" · 八链周期/次"],
    [fmt(g.ratios[g.best_rvv+"_over_acc4"].paired_median,2)+"×","16×512 累加版对 RVV"],
    [fmt(c.digits.ratios.acc.paired_median,2)+"×","分类累加版对 RVV"]];
  put("headlines",stats.map(([v,k])=>`<div><b>${v}</b>${k}</div>`).join(""));
  overview();application();physical();verification();
}
$("arch").onchange=update;
update();floorplan();
