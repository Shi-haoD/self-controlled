import{t as e}from"./channel-OXaaOQsu.js";import{t}from"./graphlib-B9IFVqXa.js";import{A as n,Dt as r,E as i,Ft as a,Gt as o,R as s,Vt as c,Wt as l,c as u,m as d,ot as f,v as p,w as m,x as h,z as g}from"./dist-tIcKIVjO.js";import{t as _}from"./index-3862675e-DN0t4pqa.js";function v(e,t){return!!e.children(t).length}function y(e){return x(e.v)+`:`+x(e.w)+`:`+x(e.name)}var b=/:/g;function x(e){return e?String(e).replace(b,`\\:`):``}function S(e,t){t&&e.attr(`style`,t)}function C(e,t,n){t&&e.attr(`class`,t).attr(`class`,n+` `+e.attr(`class`))}function w(e,t){var n=t.graph();if(f(n)){var i=n.transition;if(r(i))return i(e)}return e}function T(e,t){var n=e.append(`foreignObject`).attr(`width`,`100000`),r=n.append(`xhtml:div`);r.attr(`xmlns`,`http://www.w3.org/1999/xhtml`);var i=t.label;switch(typeof i){case`function`:r.insert(i);break;case`object`:r.insert(function(){return i});break;default:r.html(i)}S(r,t.labelStyle),r.style(`display`,`inline-block`),r.style(`white-space`,`nowrap`);var a=r.node().getBoundingClientRect();return n.attr(`width`,a.width).attr(`height`,a.height),n}var E={},D=function(e){let t=Object.keys(e);for(let n of t)E[n]=e[n]},O=async function(e,t,r,a,o,s){let c=a.select(`[id="${r}"]`),l=Object.keys(e);for(let r of l){let a=e[r],l=`default`;a.classes.length>0&&(l=a.classes.join(` `)),l+=` flowchart-label`;let f=h(a.styles),m=a.text===void 0?a.id:a.text,g;if(i.info(`vertex`,a,a.labelType),a.labelType===`markdown`)i.info(`vertex`,a,a.labelType);else if(d(p().flowchart.htmlLabels))g=T(c,{label:m}).node(),g.parentNode.removeChild(g);else{let e=o.createElementNS(`http://www.w3.org/2000/svg`,`text`);e.setAttribute(`style`,f.labelStyle.replace(`color:`,`fill:`));let t=m.split(u.lineBreakRegex);for(let n of t){let t=o.createElementNS(`http://www.w3.org/2000/svg`,`tspan`);t.setAttributeNS(`http://www.w3.org/XML/1998/namespace`,`xml:space`,`preserve`),t.setAttribute(`dy`,`1em`),t.setAttribute(`x`,`1`),t.textContent=n,e.appendChild(t)}g=e}let _=0,v=``;switch(a.type){case`round`:_=5,v=`rect`;break;case`square`:v=`rect`;break;case`diamond`:v=`question`;break;case`hexagon`:v=`hexagon`;break;case`odd`:v=`rect_left_inv_arrow`;break;case`lean_right`:v=`lean_right`;break;case`lean_left`:v=`lean_left`;break;case`trapezoid`:v=`trapezoid`;break;case`inv_trapezoid`:v=`inv_trapezoid`;break;case`odd_right`:v=`rect_left_inv_arrow`;break;case`circle`:v=`circle`;break;case`ellipse`:v=`ellipse`;break;case`stadium`:v=`stadium`;break;case`subroutine`:v=`subroutine`;break;case`cylinder`:v=`cylinder`;break;case`group`:v=`rect`;break;case`doublecircle`:v=`doublecircle`;break;default:v=`rect`}let y=await n(m,p());t.setNode(a.id,{labelStyle:f.labelStyle,shape:v,labelText:y,labelType:a.labelType,rx:_,ry:_,class:l,style:f.style,id:a.id,link:a.link,linkTarget:a.linkTarget,tooltip:s.db.getTooltip(a.id)||``,domId:s.db.lookUpDomId(a.id),haveCallback:a.haveCallback,width:a.type===`group`?500:void 0,dir:a.dir,type:a.type,props:a.props,padding:p().flowchart.padding}),i.info(`setNode`,{labelStyle:f.labelStyle,labelType:a.labelType,shape:v,labelText:y,rx:_,ry:_,class:l,style:f.style,id:a.id,domId:s.db.lookUpDomId(a.id),width:a.type===`group`?500:void 0,type:a.type,dir:a.dir,props:a.props,padding:p().flowchart.padding})}},k=async function(e,t,r){i.info(`abc78 edges = `,e);let a=0,o={},s,l;if(e.defaultStyle!==void 0){let t=h(e.defaultStyle);s=t.style,l=t.labelStyle}for(let r of e){a++;let d=`L-`+r.start+`-`+r.end;o[d]===void 0?(o[d]=0,i.info(`abc78 new entry`,d,o[d])):(o[d]++,i.info(`abc78 new entry`,d,o[d]));let f=d+`-`+o[d];i.info(`abc78 new link id to be used is`,d,f,o[d]);let g=`LS-`+r.start,_=`LE-`+r.end,v={style:``,labelStyle:``};switch(v.minlen=r.length||1,v.arrowhead=r.type===`arrow_open`?`none`:`normal`,v.arrowTypeStart=`arrow_open`,v.arrowTypeEnd=`arrow_open`,r.type){case`double_arrow_cross`:v.arrowTypeStart=`arrow_cross`;case`arrow_cross`:v.arrowTypeEnd=`arrow_cross`;break;case`double_arrow_point`:v.arrowTypeStart=`arrow_point`;case`arrow_point`:v.arrowTypeEnd=`arrow_point`;break;case`double_arrow_circle`:v.arrowTypeStart=`arrow_circle`;case`arrow_circle`:v.arrowTypeEnd=`arrow_circle`}let y=``,b=``;switch(r.stroke){case`normal`:y=`fill:none;`,s!==void 0&&(y=s),l!==void 0&&(b=l),v.thickness=`normal`,v.pattern=`solid`;break;case`dotted`:v.thickness=`normal`,v.pattern=`dotted`,v.style=`fill:none;stroke-width:2px;stroke-dasharray:3;`;break;case`thick`:v.thickness=`thick`,v.pattern=`solid`,v.style=`stroke-width: 3.5px;fill:none;`;break;case`invisible`:v.thickness=`invisible`,v.pattern=`solid`,v.style=`stroke-width: 0;fill:none;`}if(r.style!==void 0){let e=h(r.style);y=e.style,b=e.labelStyle}v.style=v.style+=y,v.labelStyle=v.labelStyle+=b,v.curve=r.interpolate===void 0?e.defaultInterpolate===void 0?m(E.curve,c):m(e.defaultInterpolate,c):m(r.interpolate,c),r.text===void 0?r.style!==void 0&&(v.arrowheadStyle=`fill: #333`):(v.arrowheadStyle=`fill: #333`,v.labelpos=`c`),v.labelType=r.labelType,v.label=await n(r.text.replace(u.lineBreakRegex,`
`),p()),r.style===void 0&&(v.style=v.style||`stroke: #333; stroke-width: 1.5px;fill:none;`),v.labelStyle=v.labelStyle.replace(`color:`,`fill:`),v.id=f,v.classes=`flowchart-link `+g+` `+_,t.setEdge(r.start,r.end,v,a)}},A={setConf:D,addVertices:O,addEdges:k,getClasses:function(e,t){return t.db.getClasses()},draw:async function(e,n,r,a){i.info(`Drawing flowchart`);let c=a.db.getDirection();c===void 0&&(c=`TD`);let{securityLevel:u,flowchart:d}=p(),f=d.nodeSpacing||50,m=d.rankSpacing||50,h;u===`sandbox`&&(h=l(`#i`+n));let v=l(u===`sandbox`?h.nodes()[0].contentDocument.body:`body`),y=u===`sandbox`?h.nodes()[0].contentDocument:document,b=new t({multigraph:!0,compound:!0}).setGraph({rankdir:c,nodesep:f,ranksep:m,marginx:0,marginy:0}).setDefaultEdgeLabel(function(){return{}}),x,S=a.db.getSubGraphs();i.info(`Subgraphs - `,S);for(let e=S.length-1;e>=0;e--)x=S[e],i.info(`Subgraph - `,x),a.db.addVertex(x.id,{text:x.title,type:x.labelType},`group`,void 0,x.classes,x.dir);let C=a.db.getVertices(),w=a.db.getEdges();i.info(`Edges`,w);let T=0;for(T=S.length-1;T>=0;T--){x=S[T],o(`cluster`).append(`text`);for(let e=0;e<x.nodes.length;e++)i.info(`Setting up subgraphs`,x.nodes[e],x.id),b.setParent(x.nodes[e],x.id)}await O(C,b,n,v,y,a),await k(w,b);let E=v.select(`[id="${n}"]`),D=v.select(`#`+n+` g`);if(await _(D,b,[`point`,`circle`,`cross`],`flowchart`,n),g.insertTitle(E,`flowchartTitleText`,d.titleTopMargin,a.db.getDiagramTitle()),s(b,E,d.diagramPadding,d.useMaxWidth),a.db.indexNodes(`subGraph`+T),!d.htmlLabels){let e=y.querySelectorAll(`[id="`+n+`"] .edgeLabel .label`);for(let t of e){let e=t.getBBox(),n=y.createElementNS(`http://www.w3.org/2000/svg`,`rect`);n.setAttribute(`rx`,0),n.setAttribute(`ry`,0),n.setAttribute(`width`,e.width),n.setAttribute(`height`,e.height),t.insertBefore(n,t.firstChild)}}Object.keys(C).forEach(function(e){let t=C[e];if(t.link){let r=l(`#`+n+` [id="`+e+`"]`);if(r){let e=y.createElementNS(`http://www.w3.org/2000/svg`,`a`);e.setAttributeNS(`http://www.w3.org/2000/svg`,`class`,t.classes.join(` `)),e.setAttributeNS(`http://www.w3.org/2000/svg`,`href`,t.link),e.setAttributeNS(`http://www.w3.org/2000/svg`,`rel`,`noopener`),u===`sandbox`?e.setAttributeNS(`http://www.w3.org/2000/svg`,`target`,`_top`):t.linkTarget&&e.setAttributeNS(`http://www.w3.org/2000/svg`,`target`,t.linkTarget);let n=r.insert(function(){return e},`:first-child`),i=r.select(`.label-container`);i&&n.append(function(){return i.node()});let a=r.select(`.label`);a&&n.append(function(){return a.node()})}}})}},j=(t,n)=>{let r=e,i=r(t,`r`),o=r(t,`g`),s=r(t,`b`);return a(i,o,s,n)},M=e=>`.label {
    font-family: ${e.fontFamily};
    color: ${e.nodeTextColor||e.textColor};
  }
  .cluster-label text {
    fill: ${e.titleColor};
  }
  .cluster-label span,p {
    color: ${e.titleColor};
  }

  .label text,span,p {
    fill: ${e.nodeTextColor||e.textColor};
    color: ${e.nodeTextColor||e.textColor};
  }

  .node rect,
  .node circle,
  .node ellipse,
  .node polygon,
  .node path {
    fill: ${e.mainBkg};
    stroke: ${e.nodeBorder};
    stroke-width: 1px;
  }
  .flowchart-label text {
    text-anchor: middle;
  }
  // .flowchart-label .text-outer-tspan {
  //   text-anchor: middle;
  // }
  // .flowchart-label .text-inner-tspan {
  //   text-anchor: start;
  // }

  .node .katex path {
    fill: #000;
    stroke: #000;
    stroke-width: 1px;
  }

  .node .label {
    text-align: center;
  }
  .node.clickable {
    cursor: pointer;
  }

  .arrowheadPath {
    fill: ${e.arrowheadColor};
  }

  .edgePath .path {
    stroke: ${e.lineColor};
    stroke-width: 2.0px;
  }

  .flowchart-link {
    stroke: ${e.lineColor};
    fill: none;
  }

  .edgeLabel {
    background-color: ${e.edgeLabelBackground};
    rect {
      opacity: 0.5;
      background-color: ${e.edgeLabelBackground};
      fill: ${e.edgeLabelBackground};
    }
    text-align: center;
  }

  /* For html labels only */
  .labelBkg {
    background-color: ${j(e.edgeLabelBackground,.5)};
    // background-color: 
  }

  .cluster rect {
    fill: ${e.clusterBkg};
    stroke: ${e.clusterBorder};
    stroke-width: 1px;
  }

  .cluster text {
    fill: ${e.titleColor};
  }

  .cluster span,p {
    color: ${e.titleColor};
  }
  /* .cluster div {
    color: ${e.titleColor};
  } */

  div.mermaidTooltip {
    position: absolute;
    text-align: center;
    max-width: 200px;
    padding: 2px;
    font-family: ${e.fontFamily};
    font-size: 12px;
    background: ${e.tertiaryColor};
    border: 1px solid ${e.border2};
    border-radius: 2px;
    pointer-events: none;
    z-index: 100;
  }

  .flowchartTitleText {
    text-anchor: middle;
    font-size: 18px;
    fill: ${e.textColor};
  }
`;export{S as a,v as c,C as i,M as n,w as o,T as r,y as s,A as t};