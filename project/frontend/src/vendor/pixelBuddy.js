import React from "react";
/* AgentCheck Pixelfiguren – window.PixelBuddy (plain JS, React.createElement, kein JSX)
   Props: role, action, say, scale, facing, className, style */
(function () {
  'use strict';
  if (typeof window === 'undefined') return;

  var W = 16, H = 18;

  var ROLES = {
    orchestrator: { label: 'Orchestrator', main: '#6C7BFF', dark: '#3D4AC7', acc: '#AEB7FF', light: '#DDE1FF' },
    blind:        { label: 'Blind-Tester', main: '#3DD1C5', dark: '#1E8F87', acc: '#8DEDE4', light: '#D3FAF6' },
    spec:         { label: 'Spec-Tester',  main: '#FFB454', dark: '#C47A1E', acc: '#FFD199', light: '#FFEBD0' },
    whitebox:     { label: 'Whitebox',     main: '#C792EA', dark: '#8A55B0', acc: '#E3C4F7', light: '#F3E6FC' },
    verifier:     { label: 'Verifier',     main: '#3DD17A', dark: '#219A52', acc: '#7EE2A0', light: '#D6F7E3' },
    bug:          { label: 'Fehler',       main: '#FF5A45', dark: '#B2321F', acc: '#FFB4A6', light: '#FFE0DA' }
  };
  var ACTIONS = ['idle', 'walk', 'talk', 'think', 'alarm', 'celebrate'];

  function grid() { var g = []; for (var y = 0; y < H; y++) g.push(new Array(W).fill('.')); return g; }
  function put(g, x, y, c) { if (x >= 0 && x < W && y >= 0 && y < H) g[y][x] = c; }
  function rect(g, x0, y0, x1, y1, c) { for (var y = y0; y <= y1; y++) for (var x = x0; x <= x1; x++) put(g, x, y, c); }
  function hline(g, x0, x1, y, c) { rect(g, x0, y, x1, y, c); }
  function strs(g) { return g.map(function (r) { return r.join(''); }); }

  /* ---------------- Person (16×18) ---------------- */
  function person(role, frame, o) {
    o = o || {};
    var g = grid();
    // hair / head
    rect(g, 5, 3, 10, 4, 'H');
    rect(g, 4, 5, 11, 9, 'S');
    put(g, 4, 5, 'H'); put(g, 11, 5, 'H');
    rect(g, 5, 5, 10, 5, 'H');
    // eyes
    if (o.blink) { put(g, 6, 7, 'O'); put(g, 9, 7, 'O'); }
    else { rect(g, 6, 6, 6, 7, 'E'); rect(g, 9, 6, 9, 7, 'E'); }
    // mouth
    if (o.mouth) rect(g, 7, 9, 8, 9, 'O'); else hline(g, 7, 8, 9, 'M');
    // body
    rect(g, 4, 11, 11, 14, 'C');
    rect(g, 7, 11, 8, 11, 'L'); // collar
    put(g, 7, 13, 'A'); // emblem
    // legs
    var dy = o.bob ? 1 : 0;
    if (frame === 1) { // left leg forward (down), right lifted
      rect(g, 4, 15, 6, 16, 'P'); rect(g, 4, 17, 6, 17, 'B');
      rect(g, 9, 15, 11, 15, 'P'); rect(g, 9, 16, 11, 16, 'B');
    } else if (frame === 2) {
      rect(g, 9, 15, 11, 16, 'P'); rect(g, 9, 17, 11, 17, 'B');
      rect(g, 4, 15, 6, 15, 'P'); rect(g, 4, 16, 6, 16, 'B');
    } else {
      rect(g, 5, 15, 6, 16, 'P'); rect(g, 9, 15, 10, 16, 'P');
      rect(g, 4, 17, 6, 17, 'B'); rect(g, 9, 17, 11, 17, 'B');
    }
    // arms
    if (o.arms === 'up') {
      rect(g, 2, 7, 3, 10, 'C'); put(g, 2, 6, 'S'); put(g, 3, 6, 'S');
      rect(g, 12, 7, 13, 10, 'C'); put(g, 12, 6, 'S'); put(g, 13, 6, 'S');
    } else if (o.arms === 'walkA') {
      rect(g, 3, 11, 3, 13, 'C'); put(g, 3, 14, 'S');
      rect(g, 12, 11, 12, 12, 'C'); put(g, 12, 13, 'S');
    } else if (o.arms === 'walkB') {
      rect(g, 3, 11, 3, 12, 'C'); put(g, 3, 13, 'S');
      rect(g, 12, 11, 12, 13, 'C'); put(g, 12, 14, 'S');
    } else if (o.arms === 'hold') {
      rect(g, 3, 11, 3, 13, 'C'); put(g, 3, 14, 'S');
      rect(g, 12, 11, 12, 12, 'C'); put(g, 13, 12, 'S');
    } else {
      rect(g, 3, 11, 3, 13, 'C'); put(g, 3, 14, 'S');
      rect(g, 12, 11, 12, 13, 'C'); put(g, 12, 14, 'S');
    }
    // accessories
    if (role === 'orchestrator') {
      // gold crown
      put(g, 5, 0, 'Y'); put(g, 7, 0, 'Y'); put(g, 10, 0, 'Y');
      rect(g, 5, 1, 10, 2, 'Y'); put(g, 7, 2, 'R');
      // headset band + ear cup + mic
      hline(g, 5, 10, 3, 'K'); put(g, 4, 4, 'K');
      rect(g, 3, 6, 3, 8, 'K'); put(g, 4, 9, 'K'); put(g, 5, 9, 'K');
    } else if (role === 'blind') {
      // sunglasses
      rect(g, 5, 6, 7, 7, 'K'); rect(g, 8, 6, 10, 7, 'K');
      put(g, 5, 6, 'G'); put(g, 8, 6, 'G');
      put(g, 4, 6, 'K'); put(g, 11, 6, 'K');
      // white cane
      for (var i = 0; i < 4; i++) put(g, 13 + (i > 1 ? 1 : 0), 13 + i, 'W');
      put(g, 14, 17, 'R');
    } else if (role === 'spec') {
      // clipboard held in front
      rect(g, 10, 10, 14, 15, 'N'); rect(g, 11, 11, 13, 14, 'W');
      put(g, 12, 9, 'D');
      hline(g, 11, 13, 11, 'D'); hline(g, 11, 12, 12, 'D'); hline(g, 11, 13, 13, 'D');
      put(g, 9, 12, 'S');
    } else if (role === 'whitebox') {
      // magnifying glass in right hand
      rect(g, 12, 8, 14, 8, 'K'); put(g, 11, 9, 'K'); put(g, 15, 9, 'K');
      put(g, 11, 10, 'K'); put(g, 15, 10, 'K');
      rect(g, 12, 9, 14, 10, 'G');
      rect(g, 12, 11, 14, 11, 'K');
      put(g, 12, 12, 'N'); put(g, 11, 13, 'N');
      put(g, 12, 9, 'W');
    } else if (role === 'verifier') {
      // shield in front of body
      rect(g, 9, 11, 14, 13, 'A'); rect(g, 10, 14, 13, 14, 'A'); hline(g, 11, 12, 15, 'A');
      put(g, 10, 12, 'W'); put(g, 11, 13, 'W'); put(g, 12, 12, 'W'); put(g, 13, 11, 'W');
      put(g, 9, 12, 'S');
    }
    return strs(g);
  }

  /* ---------------- Bug creature (16×18) ---------------- */
  function bug(frame, o) {
    o = o || {};
    var g = grid();
    // antennae
    put(g, 4, 3, 'K'); put(g, 11, 3, 'K'); put(g, 5, 4, 'K'); put(g, 10, 4, 'K');
    // body
    rect(g, 5, 5, 10, 5, 'C');
    rect(g, 4, 6, 11, 6, 'C');
    rect(g, 3, 7, 12, 13, 'C');
    rect(g, 4, 14, 11, 14, 'C');
    rect(g, 5, 15, 10, 15, 'C');
    // spots
    put(g, 5, 11, 'D'); rect(g, 9, 12, 10, 12, 'D'); put(g, 7, 14, 'D');
    // center stripe
    for (var y = 10; y <= 15; y++) put(g, 8, y, 'D');
    // eyes (big, angry brows)
    rect(g, 5, 7, 6, 8, 'W'); rect(g, 9, 7, 10, 8, 'W');
    if (o.blink) { hline(g, 5, 6, 8, 'K'); hline(g, 9, 10, 8, 'K'); }
    else { put(g, 6, 8, 'K'); put(g, 9, 8, 'K'); }
    put(g, 4, 6, 'K'); put(g, 5, 7, 'K'); put(g, 11, 6, 'K'); put(g, 10, 7, 'K');
    // mouth (fangs)
    if (o.mouth) { rect(g, 7, 10, 8, 11, 'K'); }
    else { hline(g, 6, 9, 10, 'K'); put(g, 6, 11, 'W'); put(g, 9, 11, 'W'); }
    // legs
    if (frame === 1) {
      put(g, 2, 8, 'K'); put(g, 1, 9, 'K'); put(g, 2, 11, 'K');
      put(g, 13, 9, 'K'); put(g, 14, 10, 'K'); put(g, 13, 12, 'K'); put(g, 14, 13, 'K');
      put(g, 4, 16, 'K'); put(g, 11, 16, 'K'); put(g, 10, 17, 'K');
    } else if (frame === 2) {
      put(g, 2, 9, 'K'); put(g, 1, 10, 'K'); put(g, 2, 12, 'K'); put(g, 1, 13, 'K');
      put(g, 13, 8, 'K'); put(g, 14, 9, 'K'); put(g, 13, 11, 'K');
      put(g, 5, 16, 'K'); put(g, 4, 17, 'K'); put(g, 11, 16, 'K');
    } else {
      put(g, 2, 8, 'K'); put(g, 1, 9, 'K'); put(g, 2, 11, 'K'); put(g, 1, 12, 'K');
      put(g, 13, 8, 'K'); put(g, 14, 9, 'K'); put(g, 13, 11, 'K'); put(g, 14, 12, 'K');
      put(g, 4, 16, 'K'); put(g, 11, 16, 'K');
    }
    return strs(g);
  }

  function palette(role) {
    var r = ROLES[role];
    return {
      '.': null,
      H: '#2B2233', S: '#F2C9A0', E: '#1A1F2B', O: '#1A1F2B', M: '#B5705A',
      C: r.main, D: r.dark, A: r.acc, L: r.light,
      P: '#2A3244', B: '#12161F',
      Y: '#FFD23F', R: '#FF4D4D', K: '#0B0E14', G: '#9BE7FF', W: '#FFFFFF',
      N: '#8A5A2B',
      X: '#FF3B30'
    };
  }

  function spriteRects(rows, pal, h) {
    var h2 = React.createElement, out = [], key = 0;
    for (var y = 0; y < rows.length; y++) {
      var row = rows[y], x = 0;
      while (x < row.length) {
        var c = row[x];
        if (c === '.' || !pal[c]) { x++; continue; }
        var x2 = x;
        while (x2 + 1 < row.length && row[x2 + 1] === c) x2++;
        out.push(h2('rect', { key: key++, x: x, y: y, width: x2 - x + 1, height: 1, fill: pal[c] }));
        x = x2 + 1;
      }
    }
    return out;
  }

  /* tiny 3×5 pixel font for symbols */
  var GLYPH = {
    '!': ['.X.', '.X.', '.X.', '...', '.X.'],
    '?': ['XXX', '..X', '.XX', '...', '.X.']
  };

  var CSS = [
    '.pb{position:relative;display:inline-flex;flex-direction:column;align-items:center;vertical-align:bottom;--pb-s:4;line-height:0}',
    '.pb-stage{position:relative;width:calc(16px*var(--pb-s));height:calc(18px*var(--pb-s));overflow:visible}',
    '.pb-flip{position:absolute;inset:0;transform-origin:50% 100%}',
    '.pb-left .pb-flip{transform:scaleX(-1)}',
    '.pb-motion{position:absolute;inset:0;transform-origin:50% 100%}',
    '.pb-svg{position:absolute;left:0;top:0;width:100%;height:100%;shape-rendering:crispEdges;image-rendering:pixelated;image-rendering:crisp-edges;overflow:visible}',
    '.pb-f{opacity:0}',
    '.pb-f0{opacity:1}',
    /* idle: bob + blink */
    '.pb-idle .pb-motion{animation:pb-bob 1.6s steps(2,end) infinite}',
    '.pb-idle .pb-blink,.pb-talk .pb-blink,.pb-think .pb-blink{animation:pb-blink 3.4s steps(1,end) infinite}',
    /* walk: 4-step cycle */
    '.pb-walk .pb-motion{animation:pb-walkbob .48s steps(2,end) infinite}',
    '.pb-walk .pb-f0{animation:pb-w0 .48s steps(1,end) infinite}',
    '.pb-walk .pb-w1{animation:pb-w1 .48s steps(1,end) infinite}',
    '.pb-walk .pb-w2{animation:pb-w2 .48s steps(1,end) infinite}',
    /* talk: mouth */
    '.pb-talk .pb-motion{animation:pb-bob 1.2s steps(2,end) infinite}',
    '.pb-talk .pb-mouth{animation:pb-mouth .36s steps(1,end) infinite}',
    /* think */
    '.pb-think .pb-motion{animation:pb-bob 2.2s steps(2,end) infinite}',
    /* alarm: shake */
    '.pb-alarm .pb-motion{animation:pb-shake .3s steps(2,end) infinite}',
    '.pb-alarm .pb-mouth{opacity:1}',
    /* celebrate: jump */
    '.pb-celebrate .pb-motion{animation:pb-jump .7s steps(6,end) infinite}',
    /* overlays */
    '.pb-ov{position:absolute;pointer-events:none;shape-rendering:crispEdges;image-rendering:pixelated;overflow:visible}',
    '.pb-thinkdots{display:none;right:calc(-1px*var(--pb-s));top:calc(-5px*var(--pb-s));width:calc(9px*var(--pb-s));height:calc(3px*var(--pb-s))}',
    '.pb-thinkdots rect{opacity:.15;animation:pb-dot 1.2s steps(1,end) infinite}',
    '.pb-thinkdots rect:nth-child(2){animation-delay:.3s}',
    '.pb-thinkdots rect:nth-child(3){animation-delay:.6s}',
    '.pb-bang{right:calc(-4px*var(--pb-s));top:calc(2px*var(--pb-s));width:calc(3px*var(--pb-s));height:calc(5px*var(--pb-s));animation:pb-bang .6s steps(2,end) infinite;filter:drop-shadow(0 0 calc(1px*var(--pb-s)) rgba(255,59,48,.8))}',
    '.pb-q{right:calc(-4px*var(--pb-s));top:calc(0px*var(--pb-s));width:calc(3px*var(--pb-s));height:calc(5px*var(--pb-s));animation:pb-qbob 1.2s steps(2,end) infinite}',
    '.pb-spark{position:absolute;width:calc(1px*var(--pb-s));height:calc(1px*var(--pb-s));background:#FFD23F;opacity:0;box-shadow:0 calc(-1px*var(--pb-s)) 0 #FFD23F,0 calc(1px*var(--pb-s)) 0 #FFD23F,calc(-1px*var(--pb-s)) 0 0 #FFD23F,calc(1px*var(--pb-s)) 0 0 #FFD23F}',
    '.pb-celebrate .pb-spark{animation:pb-spark .9s steps(3,end) infinite}',
    '.pb-spark.s1{left:calc(-2px*var(--pb-s));top:calc(3px*var(--pb-s))}',
    '.pb-spark.s2{right:calc(-2px*var(--pb-s));top:calc(1px*var(--pb-s));animation-delay:.3s!important;background:#7EE2A0;box-shadow:0 calc(-1px*var(--pb-s)) 0 #7EE2A0,0 calc(1px*var(--pb-s)) 0 #7EE2A0,calc(-1px*var(--pb-s)) 0 0 #7EE2A0,calc(1px*var(--pb-s)) 0 0 #7EE2A0}',
    '.pb-spark.s3{left:calc(7px*var(--pb-s));top:calc(-4px*var(--pb-s));animation-delay:.6s!important;background:#AEB7FF;box-shadow:0 calc(-1px*var(--pb-s)) 0 #AEB7FF,0 calc(1px*var(--pb-s)) 0 #AEB7FF,calc(-1px*var(--pb-s)) 0 0 #AEB7FF,calc(1px*var(--pb-s)) 0 0 #AEB7FF}',
    '.pb-shadow{position:absolute;left:calc(3px*var(--pb-s));bottom:calc(-1px*var(--pb-s));width:calc(10px*var(--pb-s));height:calc(1px*var(--pb-s));background:rgba(0,0,0,.45)}',
    /* speech bubble */
    '.pb-bubble{position:relative;margin-bottom:calc(2px*var(--pb-s));max-width:calc(56px*var(--pb-s));min-width:calc(8px*var(--pb-s));background:#F4F6FB;color:#0B0E14;',
    ' font-family:"JetBrains Mono",ui-monospace,Menlo,Consolas,monospace;font-weight:700;font-size:max(11px,calc(3.2px*var(--pb-s)));line-height:1.35;text-align:left;',
    ' padding:calc(1.4px*var(--pb-s)) calc(2px*var(--pb-s));',
    ' box-shadow:0 calc(-1px*var(--pb-s)) 0 0 #F4F6FB,0 calc(1px*var(--pb-s)) 0 0 #F4F6FB,calc(-1px*var(--pb-s)) 0 0 0 #F4F6FB,calc(1px*var(--pb-s)) 0 0 0 #F4F6FB,',
    '  0 calc(-2px*var(--pb-s)) 0 0 #0B0E14,0 calc(2px*var(--pb-s)) 0 0 #0B0E14,calc(-2px*var(--pb-s)) 0 0 0 #0B0E14,calc(2px*var(--pb-s)) 0 0 0 #0B0E14,',
    '  calc(1px*var(--pb-s)) calc(3px*var(--pb-s)) 0 0 rgba(0,0,0,.0);white-space:pre-wrap;word-break:break-word;image-rendering:pixelated}',
    '.pb-bubble-alarm{background:#FFE3DF;box-shadow:0 calc(-1px*var(--pb-s)) 0 0 #FFE3DF,0 calc(1px*var(--pb-s)) 0 0 #FFE3DF,calc(-1px*var(--pb-s)) 0 0 0 #FFE3DF,calc(1px*var(--pb-s)) 0 0 0 #FFE3DF,0 calc(-2px*var(--pb-s)) 0 0 #FF3B30,0 calc(2px*var(--pb-s)) 0 0 #FF3B30,calc(-2px*var(--pb-s)) 0 0 0 #FF3B30,calc(2px*var(--pb-s)) 0 0 0 #FF3B30}',
    '.pb-tail{position:absolute;left:50%;bottom:calc(-4px*var(--pb-s));width:calc(3px*var(--pb-s));height:calc(1px*var(--pb-s));margin-left:calc(-1.5px*var(--pb-s));background:#F4F6FB;',
    ' box-shadow:0 calc(1px*var(--pb-s)) 0 0 #F4F6FB, calc(-1px*var(--pb-s)) 0 0 0 #0B0E14, calc(3px*var(--pb-s)) 0 0 0 #0B0E14, 0 calc(-1px*var(--pb-s)) 0 0 #F4F6FB, calc(1px*var(--pb-s)) calc(1px*var(--pb-s)) 0 0 #F4F6FB, 0 calc(2px*var(--pb-s)) 0 0 #F4F6FB, calc(-1px*var(--pb-s)) calc(1px*var(--pb-s)) 0 0 #0B0E14, calc(2px*var(--pb-s)) calc(1px*var(--pb-s)) 0 0 #0B0E14, 0 calc(3px*var(--pb-s)) 0 0 #0B0E14, calc(1px*var(--pb-s)) calc(2px*var(--pb-s)) 0 0 #0B0E14}',
    '.pb-bubble-alarm .pb-tail{background:#FFE3DF;box-shadow:0 calc(1px*var(--pb-s)) 0 0 #FFE3DF, calc(-1px*var(--pb-s)) 0 0 0 #FF3B30, calc(3px*var(--pb-s)) 0 0 0 #FF3B30, 0 calc(-1px*var(--pb-s)) 0 0 #FFE3DF, calc(1px*var(--pb-s)) calc(1px*var(--pb-s)) 0 0 #FFE3DF, 0 calc(2px*var(--pb-s)) 0 0 #FFE3DF, calc(-1px*var(--pb-s)) calc(1px*var(--pb-s)) 0 0 #FF3B30, calc(2px*var(--pb-s)) calc(1px*var(--pb-s)) 0 0 #FF3B30, 0 calc(3px*var(--pb-s)) 0 0 #FF3B30, calc(1px*var(--pb-s)) calc(2px*var(--pb-s)) 0 0 #FF3B30}',
    '.pb-cursor{display:inline-block;width:.55em;height:1em;vertical-align:-.15em;background:#0B0E14;margin-left:.1em;animation:pb-cursor .7s steps(1,end) infinite}',
    '.pb-typed{visibility:visible}',
    /* keyframes */
    '@keyframes pb-bob{0%,100%{transform:translateY(0)}50%{transform:translateY(calc(-1px*var(--pb-s)))}}',
    '@keyframes pb-blink{0%,92%{opacity:0}93%,97%{opacity:1}98%,100%{opacity:0}}',
    '@keyframes pb-walkbob{0%,100%{transform:translateY(0)}50%{transform:translateY(calc(-1px*var(--pb-s)))}}',
    '@keyframes pb-w0{0%,24.9%{opacity:1}25%,74.9%{opacity:0}75%,100%{opacity:1}}',
    '@keyframes pb-w1{0%,24.9%{opacity:0}25%,49.9%{opacity:1}50%,100%{opacity:0}}',
    '@keyframes pb-w2{0%,49.9%{opacity:0}50%,74.9%{opacity:1}75%,100%{opacity:0}}',
    '@keyframes pb-mouth{0%,49.9%{opacity:0}50%,100%{opacity:1}}',
    '@keyframes pb-shake{0%{transform:translateX(0)}25%{transform:translateX(calc(-1px*var(--pb-s)))}75%{transform:translateX(calc(1px*var(--pb-s)))}100%{transform:translateX(0)}}',
    '@keyframes pb-jump{0%,100%{transform:translateY(0)}30%{transform:translateY(calc(-3px*var(--pb-s)))}50%{transform:translateY(calc(-4px*var(--pb-s)))}70%{transform:translateY(calc(-3px*var(--pb-s)))}}',
    '@keyframes pb-dot{0%,20%{opacity:.15}25%,80%{opacity:1}85%,100%{opacity:.15}}',
    '@keyframes pb-bang{0%,100%{transform:translateY(0) scale(1);opacity:1}50%{transform:translateY(calc(-1px*var(--pb-s)));opacity:.75}}',
    '@keyframes pb-qbob{0%,100%{transform:translateY(0)}50%{transform:translateY(calc(-1px*var(--pb-s)))}}',
    '@keyframes pb-spark{0%{opacity:0;transform:scale(.5)}30%,60%{opacity:1;transform:scale(1)}100%{opacity:0;transform:scale(.5) translateY(calc(-2px*var(--pb-s)))}}',
    '@keyframes pb-cursor{0%,49%{opacity:1}50%,100%{opacity:0}}',
    /* reduced motion: no movement, bubble text immediately (handled in JS too) */
    '@media (prefers-reduced-motion: reduce){.pb *,.pb{animation:none!important;transition:none!important}.pb-cursor{display:none}.pb-thinkdots rect{opacity:1}}'
  ].join('\n');

  function injectCSS() {
    if (document.getElementById('pixel-buddy-css')) return;
    var s = document.createElement('style');
    s.id = 'pixel-buddy-css';
    s.textContent = CSS;
    (document.head || document.documentElement).appendChild(s);
  }

  function useReducedMotion() {
    var st = React.useState(function () {
      return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    });
    React.useEffect(function () {
      if (!window.matchMedia) return;
      var mq = window.matchMedia('(prefers-reduced-motion: reduce)');
      var fn = function () { st[1](!!mq.matches); };
      if (mq.addEventListener) mq.addEventListener('change', fn); else if (mq.addListener) mq.addListener(fn);
      return function () { if (mq.removeEventListener) mq.removeEventListener('change', fn); else if (mq.removeListener) mq.removeListener(fn); };
    }, []);
    return st[0];
  }

  function useTypewriter(text, reduced, speed) {
    var chars = React.useMemo(function () { return Array.from(text || ''); }, [text]);
    var st = React.useState(reduced ? chars.length : 0);
    var n = st[0], setN = st[1];
    React.useEffect(function () {
      if (reduced || !chars.length) { setN(chars.length); return; }
      setN(0);
      var i = 0;
      var t = setInterval(function () {
        i++;
        setN(i);
        if (i >= chars.length) clearInterval(t);
      }, speed);
      return function () { clearInterval(t); };
    }, [text, reduced, speed]);
    return { shown: chars.slice(0, n).join(''), done: n >= chars.length };
  }

  function Frame(props) {
    return React.createElement('svg', {
      className: 'pb-svg pb-f ' + (props.cls || ''), viewBox: '0 0 ' + W + ' ' + H,
      'aria-hidden': 'true', focusable: 'false'
    }, spriteRects(props.rows, props.pal));
  }

  function Glyph(props) {
    var rows = GLYPH[props.ch];
    var gw = rows[0].length;
    var rects = rows.map(function (r, y) {
      return r === 'X' ? React.createElement('rect', { key: y, x: gw === 1 ? 0 : 0, y: y, width: 1, height: 1, fill: props.color }) : null;
    });
    if (gw > 1) {
      rects = [];
      rows.forEach(function (r, y) { for (var x = 0; x < r.length; x++) if (r[x] === 'X') rects.push(React.createElement('rect', { key: y + '-' + x, x: x, y: y, width: 1, height: 1, fill: props.color })); });
    }
    return React.createElement('svg', { className: 'pb-ov ' + props.cls, viewBox: '0 0 ' + gw + ' ' + rows.length, 'aria-hidden': 'true' }, rects);
  }

  function PixelBuddy(props) {
    props = props || {};
    var h = React.createElement;
    var role = ROLES[props.role] ? props.role : 'orchestrator';
    var action = ACTIONS.indexOf(props.action) >= 0 ? props.action : 'idle';
    var scale = typeof props.scale === 'number' && props.scale > 0 ? props.scale : 4;
    var facing = props.facing === 'left' ? 'left' : 'right';
    var say = props.say == null ? '' : String(props.say);
    var reduced = useReducedMotion();
    var tw = useTypewriter(say, reduced, props.typeSpeed || 38);

    React.useEffect(function () { injectCSS(); }, []);
    if (typeof document !== 'undefined') injectCSS();

    var pal = palette(role);
    var isBug = role === 'bug';
    var draw = function (frame, o) { return isBug ? bug(frame, o) : person(role, frame, o); };
    var up = action === 'celebrate';

    var frames = [
      h(Frame, { key: 'f0', cls: 'pb-f0', rows: draw(0, { arms: up ? 'up' : (action === 'walk' ? 'walkA' : (role === 'spec' || role === 'verifier' || role === 'whitebox' ? 'hold' : null)) }), pal: pal }),
      h(Frame, { key: 'w1', cls: 'pb-w1', rows: draw(1, { arms: 'walkB' }), pal: pal }),
      h(Frame, { key: 'w2', cls: 'pb-w2', rows: draw(2, { arms: 'walkA' }), pal: pal }),
      h(Frame, { key: 'bl', cls: 'pb-blink', rows: draw(0, { blink: true, arms: role === 'spec' || role === 'verifier' || role === 'whitebox' ? 'hold' : null }), pal: pal }),
      h(Frame, { key: 'mo', cls: 'pb-mouth', rows: draw(0, { mouth: true, arms: up ? 'up' : (role === 'spec' || role === 'verifier' || role === 'whitebox' ? 'hold' : null) }), pal: pal })
    ];

    var overlays = [h('div', { key: 'sh', className: 'pb-shadow' })];
    if (action === 'think') {
      overlays.push(h('svg', { key: 'td', className: 'pb-ov pb-thinkdots', viewBox: '0 0 9 3', 'aria-hidden': 'true' },
        [0, 3, 6].map(function (x) { return h('g', { key: x }, h('rect', { x: x, y: 0, width: 2, height: 2, fill: '#F4F6FB' })); })));
      overlays.push(h(Glyph, { key: 'q', ch: '?', cls: 'pb-q', color: '#FFD23F' }));
    }
    if (action === 'alarm') overlays.push(h(Glyph, { key: 'b', ch: '!', cls: 'pb-bang', color: '#FF3B30' }));
    if (action === 'celebrate') {
      overlays.push(h('span', { key: 's1', className: 'pb-spark s1' }));
      overlays.push(h('span', { key: 's2', className: 'pb-spark s2' }));
      overlays.push(h('span', { key: 's3', className: 'pb-spark s3' }));
    }

    var bubble = null;
    if (say) {
      bubble = h('div', {
        className: 'pb-bubble' + (action === 'alarm' ? ' pb-bubble-alarm' : ''),
        role: 'status', 'aria-live': 'polite', 'aria-label': say
      },
        h('span', { 'aria-hidden': 'true' }, tw.shown),
        !tw.done ? h('span', { className: 'pb-cursor', 'aria-hidden': 'true' }) : null,
        h('span', { className: 'pb-tail', 'aria-hidden': 'true' })
      );
    }

    var style = Object.assign({ '--pb-s': scale }, props.style || {});
    var cls = 'pb pb-' + role + ' pb-' + action + ' pb-' + facing + (reduced ? ' pb-reduced' : '') + (props.className ? ' ' + props.className : '');

    return h('div', {
      className: cls, style: style, 'data-role': role, 'data-action': action,
      role: 'img', 'aria-label': props.label || (ROLES[role].label + (say ? ': ' + say : ''))
    },
      bubble,
      h('div', { className: 'pb-stage' },
        overlays,
        h('div', { className: 'pb-flip' }, h('div', { className: 'pb-motion' }, frames))
      )
    );
  }

  PixelBuddy.roles = Object.keys(ROLES);
  PixelBuddy.actions = ACTIONS.slice();
  PixelBuddy.roleLabels = Object.keys(ROLES).reduce(function (a, k) { a[k] = ROLES[k].label; return a; }, {});
  window.PixelBuddy = PixelBuddy;
})();

export default window.PixelBuddy;
