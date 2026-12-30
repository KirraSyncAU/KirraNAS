# KirraBackup & Sync 0.3.8 — embedded in KirraNAS (30 Dec 2026).
# Founder, concept and project management: Rasel Mahmud.
# Developers: Ashi and Arizrah. Copyright contact: KirraSyncAU@gmail.com
"""Local dashboard (127.0.0.1 only). Kirra Watch menu SOP: top menu tabs,
left submenu one panel per tab, floating dock (menu / top / Action Needed),
themes. One app: Backup jobs + Sync pairs + multiple KirraNAS servers."""
HTML = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>KirraBackup &amp; Sync</title><link rel="icon" type="image/png" href="data:image/png;base64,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"><style>
:root{--bg:#17102b;--card:#241845;--text:#f4f0ff;--muted:#bdb2e8;--accent:#a78bfa;--ok:#4ade80;--warn:#fbbf24;--bad:#f87171}
body[data-theme=white]{--bg:#f6f6fb;--card:#fff;--text:#1c1830;--muted:#5b5570;--accent:#7c3aed}
body[data-theme=kirra]{--bg:#faf9ff;--card:#fff;--text:#211a3d;--muted:#655d85;--accent:#7c3aed}
body[data-theme=midnight]{--bg:#070b16;--card:#101a2e;--text:#e8eefc;--muted:#93a4c4;--accent:#60a5fa}
body[data-theme=ocean]{--bg:#04202b;--card:#0a3442;--text:#e6fbff;--muted:#9fd3de;--accent:#22d3ee}
*{box-sizing:border-box}body{margin:0;font-family:Segoe UI,system-ui,sans-serif;background:var(--bg);color:var(--text)}
header{display:flex;gap:12px;align-items:center;padding:12px 20px;flex-wrap:wrap;cursor:pointer}
h1{font-size:22px;margin:0;display:flex;align-items:center;gap:10px}.logo{width:40px;height:40px;border-radius:9px;flex:none}h2 .logo{width:28px;height:28px;border-radius:6px;vertical-align:-7px;margin-right:8px}.sub{color:var(--muted);font-size:13px}
nav{display:flex;gap:6px;padding:0 20px 10px;overflow-x:auto;white-space:nowrap}
nav button.on,aside button.on{background:var(--accent);color:#17102b;font-weight:700}
main{padding:0 20px 100px;display:flex;gap:14px;align-items:flex-start}
aside{display:flex;flex-direction:column;gap:6px;min-width:225px;max-width:260px;position:sticky;top:10px}
.leftsec{margin-top:14px;font-size:12px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
.leftitem{text-align:left;width:100%}.leftitem small{display:block;color:var(--muted);word-break:break-all}
.treeparent{border:1px solid #a78bfa55;border-radius:10px;padding:4px;margin:4px 0}
.treerow{display:flex;align-items:center;gap:2px}.treerow .leftitem{flex:1}
.treetoggle{flex:none;padding:7px 9px;font-weight:700}
.treechildren{margin-left:18px;border-left:2px solid #a78bfa55;padding-left:6px}
.treeacts{display:flex;flex-wrap:wrap;gap:2px;margin:2px 0 4px}
.treeacts button{padding:3px 7px;font-size:12px}
aside button.sel{outline:2px solid var(--ok);font-weight:700}
#cfgwin{position:fixed;inset:0;background:#000a;display:none;align-items:center;justify-content:center;z-index:98}
#cfgwin .box{background:var(--card);color:var(--text);border:1px solid var(--accent);border-radius:14px;width:min(720px,94vw);max-height:90vh;overflow:auto;padding:16px}
aside button{text-align:left}
section.panel{flex:1;min-width:0;display:none}section.panel.on{display:block}
.card{background:var(--card);border-radius:14px;padding:16px;margin-bottom:14px}
.grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
.big{font-size:30px;font-weight:800}
.bar{height:12px;background:#0004;border-radius:8px;overflow:hidden}.bar i{display:block;height:100%;background:var(--accent);transition:width .4s}
button,select,input{background:#0003;color:var(--text);border:1px solid var(--accent);border-radius:8px;padding:7px 10px;margin:2px;cursor:pointer}
input{width:100%;cursor:text}label{font-size:12px;color:var(--muted);display:block;margin-top:8px}
.pathrow{display:flex;gap:4px}.pwrow{display:flex;gap:2px;flex:1}.pwrow input{flex:1}.eye{flex:none;padding:7px 8px}.pathrow input{flex:1}.pathrow button{white-space:nowrap}
#picker,#confirm{position:fixed;inset:0;background:#000a;display:none;align-items:center;justify-content:center;z-index:100}
#picker .box,#confirm .box{background:var(--card);color:var(--text);border:1px solid var(--accent);border-radius:14px;width:min(680px,94vw);max-height:86vh;overflow:auto;padding:16px}
.entry{display:block;width:100%;text-align:left;margin:2px 0}.entry:hover{filter:brightness(1.35)}
.ok{color:var(--ok)}.warn{color:var(--warn)}.bad{color:var(--bad)}.muted{color:var(--muted);font-size:13px}
.light{display:inline-block;width:14px;height:14px;border-radius:50%;background:#888;vertical-align:-2px}
.light.g{background:var(--ok);box-shadow:0 0 8px var(--ok)}.light.r{background:var(--bad)}.light.y{background:var(--warn)}
#dock{position:fixed;right:16px;bottom:16px;background:var(--card);border:1px solid var(--accent);border-radius:999px;padding:8px 14px;display:flex;gap:10px;z-index:50}
@media(max-width:760px){main{flex-direction:column}aside{flex-direction:row;overflow-x:auto;width:100%;position:static}}
.bar.run i{background:repeating-linear-gradient(45deg,var(--accent) 0 12px,#fff6 12px 24px);background-size:34px 100%;animation:slide 1s linear infinite}
@keyframes slide{to{background-position:34px 0}}
#shell{position:fixed;left:16px;right:16px;bottom:64px;z-index:60;background:#0b0718;color:#e9e4ff;border:1px solid var(--accent);border-radius:14px;box-shadow:0 12px 40px #000a;display:none;overflow:hidden}
#shell .shead{display:flex;gap:10px;align-items:center;padding:10px 14px;background:#1d123d;flex-wrap:wrap}
#shell .shead b{font-size:15px}#shell .bar{flex:1;min-width:140px}
#shelllog{margin:0;padding:10px 14px;height:220px;overflow:auto;font:12px/1.55 Consolas,Menlo,monospace;white-space:pre-wrap;word-break:break-word}
#shell .sfoot{padding:8px 14px;color:#bdb2e8;font-size:13px;border-top:1px solid #ffffff22}
.graphgrid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(240px,1fr))}
.donut{display:flex;gap:14px;align-items:center}.legend div{margin:4px 0}
.daybars{display:flex;gap:8px;align-items:flex-end;height:130px;padding-top:8px}
.daybar{flex:1;text-align:center;font-size:11px;color:var(--muted)}
.daybar i{display:block;margin:0 auto 4px;width:70%;min-height:3px;background:var(--accent);border-radius:6px 6px 0 0}
.helpimg{width:100%;border-radius:12px;border:1px solid var(--accent);margin:10px 0}
details{margin:6px 0}summary{cursor:pointer}
.flaggrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:6px 14px;margin:6px 0}
.flaggrid label{display:flex;gap:7px;align-items:flex-start;margin:2px 0;color:var(--text);font-size:13px}
.flaggrid input{width:auto;margin-top:2px}.flaggrid input[type=number],.flaggrid input[type=text]{width:110px}
.flaggroup{font-weight:700;color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.04em;margin:10px 0 2px}
.rcloneopts{border:1px solid #a78bfa55;border-radius:10px;padding:8px 12px;margin:10px 0}
</style></head><body>
<header onclick="showTab('overview')" title="Back to overview"><div>
<h1><img class="logo" src="data:image/png;base64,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" alt="KirraBackup &amp; Sync icon">KirraBackup &amp; Sync</h1>
<div class="sub" id="mode">Standalone on this PC — no VM, LXC or KirraNAS needed</div></div>
<span style="flex:1"></span><span id="connlight" class="sub"></span>
<button type="button" id="kirraVersion" onclick="event.stopPropagation();showTab('help','About')" title="About KirraBackup &amp; Sync — Help" aria-label="About KirraBackup and Sync" style="font-size:12px">v0.3.8</button> <label>Theme <select id="theme" onclick="event.stopPropagation()">
<option value="purple">🟣 Purple</option><option value="white">⚪ White</option>
<option value="kirra">◻ Kirra</option><option value="midnight">🌙 Midnight</option>
<option value="ocean">🌊 Ocean</option></select></label></header>
<nav id="topnav"></nav>
<main><aside id="submenu"></aside><div style="flex:1;min-width:0">

<section class="panel" data-tab="overview" data-sub="Summary">
<div class="grid" id="widgets"></div>
<div class="card"><h2>🌐 Connected servers &amp; shares</h2>
<p class="muted">Connected remote shares, configured network shares and added KirraNAS servers — select any one to configure backup in the same window.</p>
<div id="ovconnected">Loading…</div></div>
<div class="card"><h2>🛡 Essential Eight backup</h2><div id="e8"></div>
<p class="muted">3-2-1: 3 copies, 2 media, 1 off-site. Keep an offline/immutable copy ransomware cannot reach.</p></div></section>
<section class="panel" data-tab="overview" data-sub="KirraNAS servers"><div class="card"><h2>KirraNAS servers</h2><div id="ovservers"></div></div></section>

<section class="panel" data-tab="backup" data-sub="Jobs"><div class="card"><h2>Backup jobs</h2><div id="jobs">Loading…</div></div></section>
<section class="panel" data-tab="backup" data-sub="Add job"><div class="card"><h2>Add backup job</h2>
<label>Name<input id="jname" placeholder="Documents to NAS"></label>
<label>Source folder / file / rclone remote</label><div class="pathrow"><input id="jsrc" placeholder="C:\Users\Me\Documents"><button type="button" onclick="openBrowse('jsrc')">📁 Browse…</button></div>
<label>Destination folder / rclone remote</label><div class="pathrow"><input id="jdst" placeholder="\\NAS\backup\pc  or  remote:bucket/pc"><button type="button" onclick="openBrowse('jdst')">📁 Browse…</button></div>
<p class="muted"><b>No KirraNAS needed:</b> back up / sync this PC to a folder, another disk, an external USB drive, another computer, or a network share — standalone. KirraNAS is optional (progress reporting).</p>
<label>Destination type <select id="jkind"><option value="local_folder">📁 Folder on this computer</option><option value="local_disk">💽 Another disk in this computer</option><option value="external_disk">🔌 External USB drive</option><option value="other_computer">🖥 Another computer (network share)</option><option value="network_share">🌐 Network share / NAS share</option><option value="cloud_remote">☁ Cloud remote (rclone)</option></select></label>
<button type="button" onclick="testDest('jdst','jkind','jtest')">🔌 Test destination</button> <button type="button" onclick="markDrive()">🏷 Mark external drive</button><div id="jtest" class="muted"></div>
<label>Backup type <select id="jmode"><option value="incremental">Incremental — never deletes (recommended)</option>
<option value="full">Full dated snapshot</option><option value="mirror">Mirror — deletes extras (confirm)</option></select></label>
<label>Schedule <select id="jsched"><option value="daily">Daily</option><option value="hourly">Hourly</option>
<option value="weekly">Weekly</option><option value="interval">Every N minutes</option>
<option value="manual">Manual only</option></select></label>
<label>Time<input id="jtime" type="time" value="02:00"></label>
<div class="rcloneopts" id="jopts"></div>
<button onclick="addJob()">＋ Add job</button>
<p class="muted">Engine: rclone when available (remotes, cloud, SFTP/S3), built-in safe copy for local folders. Incremental never deletes.</p></div></section>

<section class="panel" data-tab="sync" data-sub="Sync pairs"><div class="card"><h2>Sync pairs — PC folders ⇄ destination</h2>
<p class="muted">One app for backup and sync (merged KirraNAS Agent). Standalone sync works to external drive / another computer / network share with no KirraNAS. Sync never deletes at the destination unless you pick Mirror and confirm.</p>
<div id="pairs"></div></div></section>
<section class="panel" data-tab="sync" data-sub="Add sync pair"><div class="card"><h2>Add sync pair</h2>
<label>KirraNAS server<select id="pserver"></select></label>
<label>Name<input id="pname" placeholder="Documents sync"></label>
<label>PC folder</label><div class="pathrow"><input id="psrc" placeholder="C:\Users\Me\Documents"><button type="button" onclick="openBrowse('psrc')">📁 Browse…</button></div>
<label>Destination folder (NAS share, external drive, another computer…)</label><div class="pathrow"><input id="pdst" placeholder="\\kirranas\sync\documents"><button type="button" onclick="openBrowse('pdst')">📁 Browse…</button></div>
<label>Destination type <select id="pkind"><option value="local_folder">📁 Folder on this computer</option><option value="local_disk">💽 Another disk in this computer</option><option value="external_disk">🔌 External USB drive</option><option value="other_computer">🖥 Another computer (network share)</option><option value="network_share">🌐 Network share / NAS share</option><option value="cloud_remote">☁ Cloud remote (rclone)</option></select></label>
<button type="button" onclick="testDest('pdst','pkind','ptest')">🔌 Test destination</button><div id="ptest" class="muted"></div>
<label>Sync type <select id="pmode"><option value="incremental">Sync — never deletes (recommended)</option>
<option value="full">Full dated snapshot</option><option value="mirror">Mirror — deletes extras (confirm)</option></select></label>
<label>Schedule <select id="psched"><option value="interval">Every N minutes</option><option value="hourly">Hourly</option>
<option value="daily">Daily</option><option value="weekly">Weekly</option><option value="manual">Manual only</option></select></label>
<label>Every N minutes<input id="pinterval" type="number" value="30" min="5"></label>
<div class="rcloneopts" id="popts"></div>
<button onclick="addPair()">＋ Add sync pair</button></div></section>

<section class="panel" data-tab="cloud" data-sub="Cloud remotes"><div class="card">
<h2><img class="logo" src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAGAAAABgCAYAAADimHc4AAAjC0lEQVR42u2deZxeVZnnv+ece++7v7UlVZV9qYSsJCQhEElCCIswIOBgB3VUbNsWUdoRl7bHnrbVtm2mtbVpHVttu10AbUkcBRpUFEwCYQlLSAIJkH2tLJXa3v29yznzx31rTVWoJBWEwK3PrarUW5X33Gf9nd/znHPgJC9jEGYlyqxeZvHWFcpk9TLLGJQxiJP92yH/gQGBWSGFWBX0+fm6aaOxGe0XdT1GOBjMWS1tgQDtm4g46knTHL9wR7MQ6B4DXaFglRZiaHIQQ7R62fUmZiXKHz/lMumr67QvlmrMZEeRxDEg3ywmD7gC16MgBXtQPGFFgvvJe78Xy/eWuuQkbiQ4bQUYgxKCwDy7wEZ3vj9w1SeVFHOJuUARvABc2/h+RGstEeIsl70BKTWW5UocT2AJEDEoRfF984pQwXeUk/sPcf6hwlCUIE4U61mFFDcSuGunXqws8U1pqwWIHPiubm8Zr3fvmif37Z0jjrVMEPlcLb7vIIQ5yzUgkMojnuhgxMh9Zuz4F8zkyRv0iIbdEtuSkCJw9UsK7y/F4l0Pmi8i+RJmsJAkBhX+lxDiy2h/3eTPGWPfbjm+JMgFe/ecJ5547L3y5S0Xk8mMxBiJlAFSBoizPPz3RCCB0YpAKwSGZKqVqdOfZPHS/9RNU9drZNRCx9DGu10t3vHXXTIdSAliMMtnBdpf1/Q9Kxa5mXKHyWTrzG8f+J/yuaevp1yOEYkUsCwPMBgEGMGb6hKm2+CCwKZcSqAsl7nzH+Ka676pa0ccMNi1Kii5q5Tn3cQle8sA/ZUgjkM6q5cpsXyt7z025ftWwrmZcpu3Z+c862d33S4ON08hkehEyACjVSj4N4nVnziKG6TUGCMo5KuoqWvmPe/7G6bPWuvhjLCDvPtLtXTHn7BmmeKStUFvJYiBEq67dvJf2ono13DbvG0vLbZ/+G/fwvMiRKI5dGCdDHp9011S+bhuDKMFN33or5h7/gMe9gjbz7vfsJft+Ozq1VjLl+Mfp4CujO2ubbpIKvsxZWX0nh1z1Xe//QOhA4Vlu2it3pLwUJQgA4LAwvcdPnLLXzBjzlofaizfd6+3l+y8vzc6Et2h54sIVsy0/BbvGSuu5+Q6YsG/fONOdezYWKKRQiXhvBVwhhaQQiV4XoR4PMMnP32THtF4RPgl54AV1bO5cEe2Kx+EU6fVKPFldNDuvddKWHPQOf/B+z+hDjU3EY3kCAIJxmCMCYHwW/egd5eMdCBx7CId7SO571efkQRuYCXVuMDjY0JgWLNMVXJ5JZk/t8ByM9mNTqo4Y//2GfqOb/xQKeVj3or3px2OSsUkH/uLW/X0854QbjZx2HHENLHklawxCMlKpBAY380ss6NyJr5rHn10hSq7MYQMKg711n06tzbw6Np3S1y0k5SjgiC4DoA1y5Rk5DIBoF1uEDHPtLeM01u2LMaJ5Ai0wLz1cVofgZZEonm2bVtA84FzDHbJBFrdAEDLWiO5ZG1gDNJouRQKYueuubKzow5LuRUFvhXXT/eW0qeQT7Jt2wKJLgmjxSLz7IK4uJHAEgJj1k0bJQyT8TV7ds8Sppflv3UNB4FnEEKzZ88sgStQ0oyi2DEJ2GIBeMKMsR3ipmzT0jJOCOVXopd5Q8PB/gzyH+vSFQLv2LExIihHtRU3slxU47sVYHtmJHGBn3d0NlclhfAx5o897FMQuhTddLjRpvIM4c/lAD8fGLWElIIZVm7LIKRPPp+iXI7qeNqXomAaASwA3wjHEmCMNL5nAxpjTjzQ143QRShgHRjKOU3gaYQUWBGBsgTGgF8MCLzw9+2owIlIEKCDvg8ohaZQSKBUgOMUh3HmbwCN71v4WoHwUJZwuhXQN9boXhDq9c67CALPUMwExBKSyfOiTD4vTuNkh+pGm0hMYgzkOwLaDrkceKnEro1FDu8qYwzEUqriFSFeLxaSLLroQY4cnsj27eeRSrUNkxJMtxJEv6hoDfTL5nWegrusPt/pk6hRXPquGhZeU8WYqVGcGGgNOggFiwApQao4APkOzfZnCzzxy3a2rssjFUQTUMjHGD9xKx+46asUi0l+evdf8cwzV5BMdGKMPE3md3CJWoNr6/UnfgPhrNEYCh0+866o4tpP1DN6qoNXBrcEbslUlCT6mpoxgEBZkrmXJpmzPMnm1Vnuu+MIh3b5xNMe73vf1wCBY7t85Ja/ZmT9fn7z6w8Si+e6q2Gn5wFDUICpwKbXYw4QQhAEmsAzvOtzjVx2Ux2+B9k2g5QCIUEoMQgiEl2UO4VM+PPzLkvRND/Gj/66g5n1X2DclK24mTRCaLxikneu+DapVDsr7/kksVg+tGRzKp4wuDytE+nKvM7CjtaGwDfc9NWxXHhtmmxbWOdTljjJ3BF+zXcaIjHFR++oQ+1M4h/xkbagS1JutobLrrobIQz3/PyTRGM5QupMnKIPDOoBAaBe3yFIQLkUcNNXxnPhtWkyreakBT9QEvc9gxCGYNLXsYMiVusqjFULxkfKADdbw6VX3o3n2axadSvJZCfmpBPz4DKVJ0rBZ/ojxMcGqcKviMorJvwqhEEog+VAvtPnij8dyeIbqoZF+L3DGkYgAoM/6evoxBwIciBkN5vpZmu58po7ufzylWRzVUjpnfITv6oCXgtuRAiDlIYg0BSzPtk2j0LGxysF3a+bQFMqBBQ6fY4dKDNhZoyrb2kg32mQSgx/fDMaVAxv/D+CUPQO2EJovEKSFTd+m1kz15PPp5DCP7Xnf/UccOZgaAgfoZzX+J6haqTF1AUpxs+MM2pKlKoRNrGkhVTguYZCp0/bYZcdG3JceE0tTlRQzJruGD68g1PgB+iq+QR1K1Atd4FVA8ZHCIPWEoHggx/8Grf/n/9LPp/Csvwhzpj/yDDUAEoJ3LLGK2kmnZvgbe+sZdbiKupG21hOaIA6CDF8V8wP8Tsse3ct5QKU8gy/9fezEKENQcMtqNZ7QJdBRir5QOOXY9Q17Oc9N/4r3/23L2DZLl1FxeGFocPsAUoJ8hmPutER3nFLIwuvriUSF7hFKoLth90rSM+En47jec7g3Bq0wcSbCBr+HHXkh+B3gJUOaWXl4+aqOf/Ch1m4YQlPP7OcRCIzhNny4BI94zlASsi2e8xZVsXn7jqHpSvq0L4g32HwvTAkSSWQqoLjZU+oklL0vPaaVUYFaI0/7m9xZ/0eXXcD+JkKUpQIodGBxTuv/zGJeCeBr0L3PcUccEZRkFCQ6/BY9u6RfPxbTaRqbLJtJgwvr6lQT8ETAo2JTcWb8h38SXdUhOMhBPilGI3jdrL8kvvJFxNho9op4iB5Yi7oNIXf6bHw6lo+8KXxuCWDW2bY4ONrwG2HCckP8BvejTflRz2EmjToUpzLlt9PXe1hPN8GoYdJAcMCM6FcDBgzNcr7/3YCbgmMFsg33PoBCUIhPI+g5mK8Cf8AQQ4hBb7nUDXyMIsWPUKxGEWI4PUTgsDguwHX3zqOZI3CK5uuec0btLxmIzyfoP696Np3gN+JkALjOSxe9AjxeJbAl8MXgk7nFhKKeZ8p85PMWVZNIfMGCjuvEpKEMfijPgMyhsDHd6OMGbebGdM3UixHh9DGw1A84PS8AGHwvYDzltcSiYclwLPjkhAYTGIGOnUhBHmMUSADFp6/Dl1hSU/bA3qo6FO7dWCwI5JJs5NhGfCsaqwzGGnQVZcijIeQBuNGmX7OC1RXteL7Vi/q+fibMx2ChDDoQBNLSqobHAK/b2HkLIhDCC0w8dkYGUGg8X2b2roWJk3cRrnshMn4VWX1qiHo1G9tNNICyxZviKL+yc7RAIxdDzJO2LwgwPI4Z+pWfN07DPWXzcDMwrByQcaE8NktB5SLOkQ+hrNvPYewKoypF7Y3B4pJE3dgWy49Kc/0kylDrAecZg6QEgpZn6P7i1g2Z2d3XVAIiTokAoPxbRrrm0kmM/i+pKetp/etK3ngDMNQBPieZvtznSFtfDbJ34TPJ0o7QRdCaCoMWivSqQxVVa34gTopKHpGqAghDSPGRc++HNAVUYN2eu1OgNYSO1KipqY1XMxyQlriDNPRgW+IJRVT5qbxXc6ylfMCYUDH52BkvNJ4RCUR+9RUtxH0mg+cekGmm7s46XoGQWCIpy3iKQsdcHZpoOtRrBqQsTAJI7tfSMRzFWZa9+shei1LksLguRqvrM/efSN0qSL8Xj1CAuKJXPeEa6geMEgS1qeUgI0xSEuQz7gcPVAMS41nUyIwIdUiSrsqnROqXwQYipyGwIbq0+WCfM1zjxxBWRVdnkUxyAiB6niwz74YPcve9R+/LUX7mlhC8cQDh9j+fI5oUhzXBj6ckOQ4uv1MvZXWCFuiOp9Htj2IUWkwfXeiccvOcNQDTh+ISgsKOZeVd+zAcw1OVIQdy5XFEad0d3VNVOoeQhBSHk542w5Ydk9U6N1lcTo2pQOD0RCNCzpaDdv+cA/KymH6pM8QsBTyCYwwJ5ThmU/ChA9tRwRN88axfbOgqqbAmMlxLEfglkPBiKF5fM9AI2BZoVC8cthN4RYNbtF0O65lgxMXRGICJwlKgTbglboR45A9JGylCZ/DK8OBHXkOHUqSrl2C0Xf3ia3hMlNJRzYVFu1PG4YOQ1+QMYanHtxGbeNc2o9KNq7dT+MEm9FNaRKpSC+K9gTSFzrMSL7i2G7Yv8Xn2L6AfLvGK/XqNjY9MNgYULYgmhRUj5KMmmoxdpZFJO2HqMy8+vRcCIEQglxniYM7Mhw54FM3ZiQdrXlGV/0EmaYP1S5ESEe0t1cjpd/VDz8kmVr9RU8f/uLUha8syeE9Haz65nqueP9sRk8ezeYnm7nnn5+nvSWPFAI7YnU3WnWvSTNdyS4A3yZm6hk7YQT14yM0NClmLbOpG6tI1kmiCYEd7dGX9qFcMBQ6DB1HNMf2BRzc6rHptyUO7MpwrPMIJtJZ4XB6m29Ph4YODG45XCNX25hk1tvGM33haHa92Mr6+9ez5HNbMET6eICSmmIxRmtFAfo42Zl+BifOtAcIjNE4MUUhW+aX336GWReNZcn105h78Ti2P3+YFx7fz4FtrRTzHkIILFuibIkUEiMDLC/N1MnncNUtNUxbokjVDSFoRSCSEKRHQuNUBdgVocLBrSke/3kda3+1j6zY2/2oYcu7xvdCsiyechg/bQTnLhlH09x6Mq1FHv7pJjasbWfevH3Ujijile3urdmMEUjbo+1IAx2daZQ10ALHk+6MO10VVAanw3mBtBSb1+3jlWebmbZwNPMumciKTy0k3+my96Vj7N7SwuE9HXS2Fii7ZbQvObdpKp/+2UjiNT1J1fQKNYjj0kTfEN8LdEgF486VvOfcODUNU7jrGxlKdjPC2DgRRd3oJKMmVTNpdj3jp9cRT9o07+rg1z/ayLYNh9C+h4rUMmvGDrDL6JKD6qUALJ+9B8aSK8RIJgpoLQc169csB/RGtQDRhI0ONJse3cuLj++jYUI10xaMYvLsBmYsHI0x0HGsyJF9HXQcKVDcadHW7BOvsfrE925CrFJnMAPrvq+yel2dLS4zFzUQG52iYWwtI8emqRoRAwMtBzNsXLOHbRsOcXR/BqMNkbiNFXXALTJn1gvgW4j+bycM23ZORmtRCU1iyDK1TlwPGEYcXZkLxBI2xhiO7O3g4I5WHv3VS9TUJxg9uYZx59RRP66aGRc04OcCVv1dnpkX28y9MkLjFDW0rugBPKOYMWx/ymX9L8sk6hU3fH4Cxw5oMm059r3cwv7trRza1U5HSwHfC7AchRNVlbUDmmLRYfLEvTRN3INfjiBlT/y3pMYvxnhp29SwIKMHmv2bQUHHa9Kc24ct1eECHysisaMKow3tR/O0NGfY9NgehJTUj03x2e8v5R1/k2bTg0V+8dU8jgP1ExUjJyhqx0pSI8IkHE2Jbkv3ylDKGooZTfuhMAkf3R3QcdQQq5ZMvyLKzEscfvPDPfzXv29BCINb8sN1xbbqGVNXg4ExKBngehaLF63HihcoZ1OoigK0ETiRMrt2T2TfgdE4jhsu8sYMCu5f8xAkhDmuh74b8FQswnIEVsRGiko5s+xRyhoSVYLF749TLhpadgUc2eGza3PAC2s93ELYgSH6hRtDiN2jaUlVo2Ts/AgLplpUNUq8kqGcg3ymRDFXJj0iimU7x6G/3mN3fYsRda0sXfQ0uhRF9toX1RgBts+zm+ZQKEaoSmUJBuyUfq1CkOh5PynDNyy7Do7t9SxsM4OkbGMwInx/qcBJht3S2dZwiVLDVIsxs6xwsV4Avgu+a/DLPRMxZYlwwuYIlF1Z2OeDVw6hqdGG5GiBHZWVRTAG3btvqTdKNOHypEIxwbVX/o6a+hbcbPK48FPOJXji6fk4jkvQZf0DJCYzVDr6tDyg8idKBRRLUbSWjB9zkMMtI5GVKbo4wd91JbTANRx80aNhsiJRK3ALBjdvKOe7YXt3G7sT71mE2kVZuAXTlxcSVJhZQfNLAZ2Hg9BA9MBCwVSs37VpHHmEa696mKAY7bMrsNYSJ1FgwzPz2bNvDIl4sYJ+zAk84FVQkDgJKmKg0KKkxg8U2UyKsWOaec87H+Rtb3uav7v9U2x5eRrx+MAQrf9glQ1rf5BHmDLXfD5JfZMVNiv7XXyQ6WnJ9/tNnkUIO4UkhMCV79284an/zLP5fo0a56MihBOmwVoGZUChFOcjNz1AVW0b5VyyO/b30A+Ch1Yv6ZM3B3umvs0qp8EFiUrscz2LSMSFys4iBsjk4qSSef7Hn9zLdf/tYZLJHBjJn71vFZ//+88SaIEQetB1VZJwYiQsw9WfS7Lu313+81MdjJ1tM36eQ8MUi9RISTQpsKICpUQfZGQMaN8Q+ODmDIX2gLYDAQe3eOx51qXQqbnqtmr2Ntts2qCxa0w3OusVebCUJpNLcOGCjVy+/DG8fKKP8LWWOLEiW1+axobNM4nHCmgthqiAVwtBfXbJGoBoMwLHcWlsaGf33nFIqYlFS0hpuGTJU9z4zgcZN2E/uhjHLcQxRtB0zk4++O5f8p0fvo/qdJZgEC+oRHP8sibdqLjhq2l2PFHmpdVlnvt/Rcr5kGmNVNCPE5NE4qHyhYDAM5RyBrdgKGU1XjlcZ1Y9WjHzsijTljuMm2mx41tmwDJhuN2koVS2GVHbyi0f+ilmoLFWvH/lfVfh+4qIU8accK3YMJUkRUUBQmj+923fZ9uecfzqgbez9eUp1I9s5VMf/THS9ihn0kipuxOWm01wzVWPsHPPOH77yFKqqzKV9o2BbQVh8AoGW8HUpRHOuThCvk3TfiCgbX9AR3NAtiWglDMUMrp7pmxHBakRkni1pGqUpHaMomZ8iICcqKCU0xQ7e3in/k8phCHQIXX+yZvvZGT9Mdx8vE/iDQJJJJVn3WMX8uymmaQS+YpBmRMqoP976VNOwkLT5bVLLn6SC+e9wJPPzeGnq67lez95Nx/9s58hpe6TsIQAvxzh4x/+Ga1tVTyzcTbV6ewgSgh7b2LVAidCuCxVghUVjGiyqZ1o4/shAgo88L1eyMsKKWllCywnpJOlMGgPiq4GAYnaMCFr0/c5u8abL8S47ZY7OW/+ZtxMEql0H9hp2T65zjR3/eJabNurdMKZIaCTIcLQV9uuxvT6rHMJ0JKLlzzNRedv4tEnz+fY0RGMrGsn8FU3DSCEwehwm/u/uu0H/P03bmHD5hnUDOQJMhTumu8VmDA3xsRFDh1HDcWsIfBC2CgIV012oaH+KCjsQutKyAInBumREi8XsOEXJfZudrGild2zCHfJ0lqQL8T4+J/ewxWXP0Y5m0QpfVz4tWMl7rpzBfsONlCVrmxqOwQFnEQOeJW2lO4cEQ48CBRuLkxSl17yBH4xig7UcRyMEIbAs4g6Hl/47Hf55nc+yKNPLqC6Klt5u3CFifY1ThyKWc2v/zHL9LdHmbAwQmqExImFMKdH0P1qzqJnL6Euwk4HUM5qtm4u88IDeaR2iDeJivDDmW6p7GCM4LaP3sXbL38UN9sX8YShRxFJZ3l07SIeeHgJ6WSOwB/qzinD2JbSs+uH6QXZdHisSr94eTy00/iuRcQK+PynfkBDQwu/euAyHMfDcbwQoopwR5QFNyaoGat55ZECux4vkRypqB6jSNUr4jWSaFKiIgLL6aEidGDwSuAVNcWMJn9M09ns09kc4JUMI6dYLHp/go3rbbQfoKyAzs44I2rbue2WnzJ//gvHTbZCOlsSiRfZu2s8//rjFUSccgXCDn2CdBJUBEOYiB1fWOgS8Ktd4R4RCrTkz/90FdOm7OXffnIDLa01pFIFLNtQyLpk2wJmXB5j9FyL1p0+h7d6tO/zObjZJSh3bQUp+qw9Cz0jHJu0BJGEIFmvaFoapXGGTapRkq4StDVnCYyiozPJBfM2ceuH76G+vpVyJoVSQb/yqsSOunR2Jrn9Wx8iX4gSi5YJtDyJE0OGsR4wHCxRV8Jzs0mWLn6GGVN3ceeqa1iz7nwCbWHJLI+sWs/VN72NdG2EZI3F2HlOyOVkNeWsoZQJy5JuoVdN2BHYMYGTEMTSkkha4MQlli2xVGguT/1uP+t+f5SGhhLvveF+rlr+BGiFm4sPKHzL9iiWbb56x4fZe6CBVLIQGtBJkpVDrgcYTswFGTN8zVZSatxcghFVWT596528fdlTrLzvcjZtmcb6ta0c3Pswb3v7ZKbOGUNVXZp4AuJJhRnVqzZg+iu355YVeJrLeOx+pZOnV++lZc8mbrzuOW54x1qqazvw8vFK0aZ/zJdEoi6Fss2Xv34zm7Y0kU7l8f1Tafk+iR2zhsYFndwAtJZIEcJAY0QfiCqlxvMtjGcze8ZOZs/YyZaXJ/OHxy/gyaensvL7ORLpHUyYWs2EKVU0jktTXZcgnopgOzaWE/ZmCiAINJ4bUMx7dLSWOXywwMHdGY41HyRlv8SSCzZw1cdfpLahFVOIUM4mjkM63Qk3XqQjk+Sr3/wQm7dOIZ3KdVv+qZBkZughaGhJ2AxZ8AYnWcCU7bB+qjTlktPnwYUI15e5xQgCmDV9F7NmbecD76rlhVeaeHbjFLa+NIrHHqyiWEogpIMdsbEdCyequnNRWNv1EKZAzOlgVP0RZk/bxYVX72Tm9GZUvIwpOLidCYQ0xwnfGIHWgkg6y+7d47j9jpvYe6CRVCrXq++fU1bA4O3pvbazNOb0PMBUUINSGidZICjbPPPsLFb913Kk1Nx280oaR7fgZhPdgu+doAHcYgQQVCXyLL3oWZYufpagGKOlrZpDR+o43FJNe3uC9kwc3wtTYTzqUp3OM6I2S2NjO6Mb2qiuyYHtgafwSzbljjhSmuPCTVfIsW0fO1lm9ZoL+Ncf3UC+GCWVLOAH8jSP6Orpne1P3ocKUMLHULGKoLK97+A5YKAXjKkkLSvATudx8zHWPjaf+x5azNaXJ4cNS1ry6b/9BDd/4H4uWfoc+BblkoOUAynC4AcKk4t3h6rGES00Nh4GpXuYMyH6GoUWEEiMb+EVLXTe7t6ha6BwoytoJpIqkO1M8qMfX8+Dv7+ISMQlGilVlhydbnUwrEUoFYTzi3ArHq9bAUaJFlMGy/ZkOpkj0FRYS/mqHtDltqH1FClkEqz+7WJ+/cgitu0ch5KaWLxQidOGTC7KP/zL+1j39Gw+eONDjJvQjClFcV3rOEX09xDPszGu09P3JAbi8cNvwkRsUMoMGh7B4MRLYASrH13AnSuvZP/BelKpPBgRsrfDUhkMOaZUIk8s4gp8C+lxpFsBtmMOlvOiFEkH0VENx4wfzBCDRfruHGAEOpDYlo+Ilelsq+Lhhxbzmz8sZPe+UTi2TzKRB0SlWyD0OsvysW2PNU/OZcMLU3nHFU9y3ZVPMKKhDco2btnGIJD9hD+QQk66ZdIIjBZYSuMkimAEm7c08fN7l/PMxunYtk+6m16A4VpiKITGCyQN9W2oiKf8goW2OdCtgDXFHYcvYuoebDn9nKb9BqGFOZECjMFxXGQ6z9H9DTx03yU8tHohzUfqiDge6VQOU7Gg4z0GMKE1eL7i7l9cxu/WLuDSJRu44uLnmTThEEgdKsOzulFTl0WfVHGuq1ZhCHNSxAXbp5yLs379bH79hwt4btM5+L4ikQit3vdFpedlOC+D1jB10n5DxIigwNGIJXcBWGb1MkssX+u7a3gcnGlzpu3R1emcdF1r4AfWAik1Bw6P4N7fLeI3j1xAa3uaaNSlKpVDa0EQiFdN1kEgEGiq0jmyuSg//9VyHvjdIs6bvZOli15g7ozd1I9sByuAQIGvCHwVrsEygywCD/m5SujRSOWD7Vfo7Sjbdo1l/fPTeOyp2ezeNwoMxOMlIk546lEPbzPMnSCBIB4tMW/WDo20pVA8LZa8kjUrwyUU4diluZei9eHG0S1y/rnbeGTdeaSThT7FE1NxJ9dTfOHr7yeTTRCPlUmnQ8H7QxB8/8sPBEoF3a7/xDMzWPf0TOpqMpzTdIDZ0/YyvekgYxqPUZ0u4ERdUMHgVqoleIp8MUpLWx279zfw0vbxvPjKBPbub6BQjBBxPOLxYiUXdJ2DeWYWFkhpyBeizD93B1MnN4MbFUoE9wIwcpkQ3cdwr5kQcXVki1NVnvTixonmM1/5sIw43oDlQ1NpSVNWECYzM7wDBoPvW5RcmyCQOLZPOlWgribDiJostbUZ0okiyWQx3Ei4UkDP5WO0ZxIca0vT2pamvTNFrhDFVEBCxPFQKqSezWt0+KhSmkwuxlc+e7dZvORF3Gy0zYna54iLtrYZgwjPkFmNJZbvLblrm/4ZE/v27Nk7g2WLXpC/WzuP6qp8CMWOP/azEmqG13ICHcYSKQMSscqenUZQKDpksvXs2D0qPN3JiOM2lO9GPlJjWQGW0iQThXA1uxFoc2peeqrQXylNJhtn4XnbWbxwa4BIWFL53wuFv0IJsSocTbcXPDcq5mWTm+140HT0cFJ/4m8+KjsycSKOX4Fkr93C995iEn1Q0ADC6zMw0SsBny6JcmrjDrfZD1lfZQV8+ys/0BMnHcUr2m12UsxgwbbWisGEQF8IDKuQ4vxDBSH1rQQO9Y3t+i8//kvTZTVdnP9rdfhZ7zaOrg9tQg8JtOh7B73/XTnAwQy+ndqZHXdlDgUUSjaf/sh9TJx0UCNiUkr9aXH+tmOsWiG7jrQd8Dhbb03T7VbS+V/4Ge/Rx+faf3fHCqTURCMefvBG3vzttYn5nmdRLDl89pb7uPbKpzystO3n3R/ay3Z+uEvGDFRRMQbBmmVKXrrW99Y0rVJJ50/wMt7652bYX/vOO2lpS5NOFronNT3o4c163qSh50DnMDxmc1GSiRKfuvkBLrv4eQ8rZQcFf7Wqda5i69aAFehBD3TuVsKXEFwywQkc524Vsd6Fnw2am+vEd++8Uj729HSMEcRjbsitGLobs95MV9d8I6w7CwqlsK688LydfOymh0zTpGaNSqug7P1BRfUN4vxdneaLSPHlviunB27V7HUAfbBuyj9JZX0G6ULg+eufn6ru/e0FYuOWiWTzYb+kZQUoeXo0wRvK7iv8l+8rtBHEY2XOnb6f69/+jLn4gpcDLGkhImg/+I+dnebWc67eUR5I+JwodnR5gvgy2jwx9b8HRvyTcuRkRBFcE+zc3cDGLRPF1p1jRPORGpHJxvB8dfbuD9GLSrGUJpUsMqq+g2mTD5n5s3braU2HIGoUxAhK5pCS5vPiou0/ARhM+AwleHcdv92+ekJ1KuJ8zATio5YjJhDxwg0ryhCUbF0q29oL5JsiG0hpiMdcoSKewjEgHXBtvKI5oiz97xL9LbF411GzEtU/5p+0AnorAcA8NSUdGK7TvrxeByyShrF2HLDNmycXG8ATBEXwNYelzdNS8V/K4V5x/rZj/WU2lPnOUFxPwAopxKru/9RsnJOgnJ/olxknpGzU4QLasz0RCIPxjBZHIo7Yj9B7xKIdmd5QHk5s9acbA4VZvcwyK1G8dXVHCLN6mWVO4Xyr/w8gT8TBjUpaAwAAAABJRU5ErkJggg==" alt="KirraBackup &amp; Sync icon">KirraBackup &amp; Sync <button title="Help" onclick="showTab('help','Help')">?</button></h2>
<p>Powered by <b>rclone</b> — sync to local folders, NAS shares and 70+ cloud storages (Google Drive, OneDrive, S3, Backblaze, WebDAV, SFTP and more).</p>
<h3>Cloud remotes <button onclick="loadRemotes()">↻ Refresh remotes</button></h3>
<div class="muted"><b>Saved remotes</b> — each with 🔌 Test / 📁 Browse / ✏ Edit / 🗑 Delete:</div><div id="remotes" class="muted">No cloud remotes yet — add one below, then press ↻ Refresh remotes.</div>
<div class="pathrow"><input id="remotename" placeholder="Remote name e.g. ip3 or gdrive">
<select id="remotetype" onchange="remoteForm()"><option value="smb">smb — Windows/NAS share</option><option value="sftp">sftp</option><option value="webdav">webdav</option><option value="drive">drive — Google Drive</option><option value="onedrive">onedrive</option><option value="s3">s3</option><option value="b2">b2 — Backblaze</option><option value="dropbox">dropbox</option><option value="box">box</option><option value="pcloud">pcloud</option></select></div>
<div id="remotefields"></div>
<p><button onclick="testRemoteForm()">1️⃣ 🔌 Test connection</button>
<button onclick="addRemote()">2️⃣ ＋ Add remote</button></p>
<div id="remotemsg" class="muted"></div><div id="remoteshares"></div>
<p class="muted">Pick the type first — the connection details for that type appear above (SMB: server/username/password; SFTP: host/port/user/password-or-key; WebDAV: URL/user/password; S3/B2: keys; Drive/OneDrive/Dropbox/Box/pCloud: browser sign-in). <b>Test connection</b> checks the details before saving. After a successful connection the <b>share/folder names list here</b> — 📁 Browse a share to select a folder (fills the Destination below). Saved remotes are usable as source/destination like <code>ip3:backup/pc</code> and appear in every Browse… picker.</p>
</div></section>
<section class="panel" data-tab="cloud" data-sub="Connect a share"><div class="card">
<h3>Connect a network share</h3>
<p class="muted">Step by step: choose type, enter details, test, pick the share, connect — it mounts under /mnt and appears in File Manager and sync jobs. On Windows it is saved here and appears in Browse… for every job.</p>
<p><button onclick="shareForm('smb')">🪟 SMB / Windows share</button><button onclick="shareForm('nfs')">🐧 NFS share</button><button onclick="shareForm('sftp')">🔒 SFTP server</button><button onclick="shareForm('webdav')">🌐 WebDAV</button></p>
<div id="shareform"></div><div id="shareresult" class="muted"></div><div id="configuredshares"></div>
</div></section>
<section class="panel" data-tab="cloud" data-sub="Backup servers"><div class="card">
<h2>🔒 Connect a backup server — Duplicati / UrBackup</h2>
<p class="muted">Connect an existing <b>Duplicati</b> (encrypted deduplicated backup, default port 8200) or <b>UrBackup</b> (PC file + image backup, default port 55414) server. Test uses its real API login; connected servers show in the left panel + Overview — select one for the same Configure backup window. Password is stored protected and never shown back.</p>
<label>Server type <select id="bstype" onchange="bsForm()"><option value="duplicati">🔒 Duplicati</option><option value="urbackup">🖥 UrBackup</option></select></label>
<label>Name<input id="bsname" placeholder="Home backup server"></label>
<label>Server address<input id="bsurl" placeholder="http://192.0.2.20:8200"></label>
<div id="bsuserrow"><label>Username (UrBackup)<input id="bsuser" placeholder="admin"></label></div>
<label>Password</label><div class="pwrow"><input id="bspass" type="password" placeholder="Interface / web login password" autocomplete="off"><button type="button" class="eye" title="Show/hide" onclick="toggleEye('bspass',this)">👁</button></div>
<p><button onclick="testBackupServer()">1️⃣ 🔌 Test connection</button>
<button onclick="addBackupServer()">2️⃣ 🟢 Connect / save</button></p>
<div id="bsmsg" class="muted"></div>
<h3>Connected backup servers</h3><div id="bslist">None yet.</div>
<p><button onclick="installBundle('duplicati')">Install Duplicati bundle</button>
<button onclick="installBundle('urbackup')">Install UrBackup bundle</button>
<span class="muted">No server yet? Install the bundle on Windows, then connect above.</span></p>
</div></section>
<section class="panel" data-tab="cloud" data-sub="Unified backup jobs"><div class="card">
<h3>Unified backup jobs (rclone + Duplicati + UrBackup)</h3>
<p class="muted">One job model, three upstream engines (credited, never forked): <b>rclone</b> cloud sync/mount, <b>Duplicati</b> encrypted deduplicated versioned backup, <b>UrBackup</b> PC file+image backup. Essential Eight: regular, versioned/encrypted, offline/immutable copy, tested restores. 3-2-1: 3 copies, 2 media, 1 off-site.</p>
<div class="grid" id="unifiedcards"></div>
<div id="unifiedjobs" class="muted">No unified jobs yet — add one below.</div>
<div class="card"><h3>🛡 Essential Eight backup</h3><div id="e8b"></div>
<p class="muted">3-2-1: 3 copies, 2 media, 1 off-site. Keep an offline/immutable copy ransomware cannot reach.</p></div>
<label>Job name<input id="uname" placeholder="Job name e.g. Family photos"></label>
<label>Source</label><div class="pathrow"><input id="usrc" placeholder="Source — browse pools, shares, home or cloud"><button onclick="openBrowse('usrc')">📁 Browse source</button></div>
<label>Destination</label><div class="pathrow"><input id="udst" placeholder="Destination — browse pools, shares, home or cloud"><button onclick="openBrowse('udst')">📁 Browse destination</button></div>
<p class="muted">No path typing needed: Browse opens a window with pools, mounted shares, home folders and your cloud remotes — click through folders, then <b>Select this folder</b>. You can also name a new sub-folder there (e.g. Backups) for the destination.</p>
<label>Engine <select id="uengine"><option value="rclone_versioned">rclone versioned copy</option><option value="rclone_sync">rclone sync</option><option value="duplicati">Duplicati</option><option value="urbackup">UrBackup</option></select></label>
<label><input type="checkbox" id="uenc" style="width:auto"> Encryption (crypt remote)</label>
<label>Retention days<input id="uret" type="number" value="30" min="1"></label>
<label>Schedule (cron)<input id="ucron" value="0 2 * * *"></label>
<label>Time<input id="utime" type="time" value="02:00"></label>
<div class="rcloneopts" id="uopts"></div>
<button onclick="addUnified()">＋ Add job</button>
<div id="umsg" class="muted"></div>
</div></section>
<section class="panel" data-tab="cloud" data-sub="Windows agent"><div class="card">
<h3>Windows agent — Setup EXE / MSI only</h3>
<p class="muted">Install KirraBackup &amp; Sync on each Windows PC from the <b>Setup EXE</b> (recommended) or <b>MSI</b> — those are the only Windows downloads offered. No kit, portable or script download.</p>
<p><button type="button" onclick="showTab('integrations','Agent download')">⬇ Download Windows agent — Setup EXE / MSI</button> (version, size, SHA-256 and steps).</p>
</div></section>
<section class="panel" data-tab="cloud" data-sub="Sync job"><div class="card">
<h3>Sync job</h3>
<p class="muted">Folder-to-folder and share-to-share sync with rsync. Pick source and destination, run now or schedule it. Works with local pools and mounted NAS shares (/mnt/nas3, /mnt/hub4, /mnt/hub6).</p>
<label>Source folder</label><div class="pathrow"><input id="ssrc" placeholder="Source folder"><button onclick="openBrowse('ssrc')">📁 Browse</button></div>
<label>Destination folder</label><div class="pathrow"><input id="sdst" placeholder="Destination folder"><button onclick="openBrowse('sdst')">📁 Browse</button></div>
<label><input type="checkbox" id="smirror" style="width:auto"> Mirror (delete files at destination that are gone from source)</label>
<label>Sync type <select id="smode"><option value="mirror">Sync (mirror)</option><option value="incremental">Sync — never deletes</option><option value="full">Full dated snapshot</option></select></label>
<label>Schedule <select id="ssched"><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="hourly">Hourly</option><option value="manual">Manual only</option></select></label>
<p id="sdays">Sun <input type="checkbox" value="6" style="width:auto"> Mon <input type="checkbox" value="0" style="width:auto"> Tue <input type="checkbox" value="1" style="width:auto"> Wed <input type="checkbox" value="2" style="width:auto"> Thu <input type="checkbox" value="3" style="width:auto"> Fri <input type="checkbox" value="4" style="width:auto"> Sat <input type="checkbox" value="5" style="width:auto"></p>
<label>Time<input id="stime" type="time" value="02:00"></label>
<label>Cron<input id="scron" value="0 2 * * *"></label>
<div class="rcloneopts" id="sopts"></div>
<button onclick="addSyncJob(true)">▶ Run now</button><button onclick="addSyncJob(false)">🗓 Schedule</button>
<div id="syncmsg" class="muted"></div>
</div></section>

<section class="panel" data-tab="servers" data-sub="My KirraNAS servers"><div class="card"><h2>🖥 My KirraNAS servers</h2>
<p class="muted">Add <b>multiple</b> KirraNAS servers. Each connects with its own <b>secret key</b> — like the KirraWatch agent token. Get the key in KirraNAS portal → Settings → Security → Agent keys (create one per PC, revoke anytime), paste it here once. It is never shown again.</p>
<div id="servers"></div></div></section>
<section class="panel" data-tab="servers" data-sub="Add KirraNAS"><div class="card"><h2>＋ Add KirraNAS server</h2><p class="muted" id="embeddednote"></p>
<label>Name<input id="sname" placeholder="Home KirraNAS"></label>
<label>KirraNAS address<input id="surl" placeholder="http://kirranas.local:8768"></label>
<label>Secret key</label><div class="pwrow"><input id="skey" type="password" placeholder="Paste secret key from KirraNAS portal" autocomplete="off"><button type="button" class="eye" title="Show/hide" onclick="toggleEye('skey',this)">👁</button></div>
<button onclick="testServer()">🔌 Test connection</button>
<button onclick="addServer()">🟢 Add &amp; connect</button>
<div id="stest" class="muted"></div>
<p class="muted">Standalone still works with no server added — service + schedule + this dashboard, nothing else running. Connected servers receive job/sync progress reports (heartbeat); backups never wait on reporting.</p></div></section>

<section class="panel" data-tab="integrations" data-sub="⭐ Main settings"><div class="card">
<h2><img class="logo" src="data:image/png;base64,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" alt="KirraBackup &amp; Sync icon">KirraBackup &amp; Sync — main settings</h2>
<div id="mainstatus" class="muted"></div>
<p class="muted">This PC's <b>agent token</b> — always-visible panel, KirraWatch structure. Agent URL: this app's address (see KirraNAS Servers for connection status). Paste the token into KirraNAS portal → Integrations / Settings → Security → Agent keys, or KirraWatch, so they can trust this PC's reports.</p>
<p class="muted"><b>Installing another agent? Use the existing token — do not generate a new one.</b> The token stays hidden until you reveal it (admin/TOTP confirm where required), auto-hides after 60 seconds, and <b>Generate NEW token</b> replaces the existing token — agents using the old token must be updated.</p>
<label>Confirm it's you — TOTP code (only if required in Settings → Security)<input id="tokcode" inputmode="numeric" placeholder="6-digit code"></label>
<button onclick="agentToken(false)">👁 Show agent token</button>
<button onclick="agentToken(true)">Generate NEW token</button>
<button onclick="copyToken()">📋 Copy</button><button onclick="hideToken()">Hide</button>
<div id="tokenbox" class="muted"></div></div></section>
<section class="panel" data-tab="integrations" data-sub="Agent download"><div class="card">
<h2>⬇ Download the Windows agent — Setup EXE / MSI only (v0.3.8)</h2>
<p class="muted">Setup EXE and MSI only — no kit, portable or script download for end users. Version, size and SHA-256 are shown for each file; a file downloads from this server only when the exact verified file is hosted here, otherwise take the same Setup EXE/MSI from the GitHub release.</p>
<div id="agentdownloads"><p class="muted">Checking this server for built agent files…</p></div>
<p class="muted"><a href="https://github.com/KirraSyncAU/KirraBackup-Sync/releases" target="_blank" rel="noopener">GitHub releases (Setup EXE / MSI)</a> · <a href="https://github.com/KirraSyncAU/KirraBackup-Sync/blob/main/docs/INSTALLATION.md" target="_blank" rel="noopener">Installation guide</a></p>
<ol>
<li>Download the Setup EXE (recommended) or MSI above.</li>
<li>Verify the SHA-256 shown for the file before running it (PowerShell: <code>Get-FileHash .\KirraBackup-Setup-0.3.8.exe</code>).</li>
<li>Install as admin — Setup EXE or MSI, same app (unsigned: SmartScreen → More info → Run anyway, only when the SHA-256 matches). Silent service + tray start; dashboard at http://127.0.0.1:8766/; closing the browser never stops backups.</li>
<li>Connect with the Agent URL + <b>existing</b> agent token from Integrations → ⭐ Main settings — do not generate a new token for another agent.</li>
<li>Add a job, Dry-run first, then Run now; confirm progress + Agent Actions entry.</li>
</ol>
</div></section>
<section class="panel" data-tab="integrations" data-sub="KirraNAS servers"><div class="card"><h2>KirraNAS servers</h2>
<p class="muted">Multiple KirraNAS, each with its own secret key. 🔌 Test before connecting; status light 🟢 connected / 🟡 testing / 🔴 failed / ⚪ disconnected — same as App Store.</p>
<div id="intservers"></div><button onclick="showTab('servers','Add KirraNAS')">＋ Add KirraNAS</button></div></section>
<section class="panel" data-tab="integrations" data-sub="Cloud &amp; shares"><div class="card"><h2>Cloud &amp; shares</h2>
<button onclick="showTab('cloud','Cloud remotes')">☁ Cloud remotes (rclone)</button>
<button onclick="showTab('cloud','Connect a share')">🌐 Connect a network share</button>
<button onclick="showTab('cloud','Backup servers')">🔒 Duplicati / UrBackup servers</button></div></section>

<section class="panel" data-tab="actions" data-sub="Agent Actions"><div class="card"><h2>⭐ Agent Actions — visual dashboard</h2>
<p class="muted">Plain-English summary first, tech detail expandable. Every run, connection and warning the agent did is logged here.</p>
<div id="actiongraph">Loading…</div></div>
<div class="card"><h3>Visual log (latest first)</h3><div id="actions"></div></div></section>

<section class="panel" data-tab="actions" data-sub="Action Needed"><div class="card"><h2>⚠ Action Needed</h2><div id="needed"></div></div></section>

<section class="panel" data-tab="help" data-sub="Start here"><div class="card"><h2>Help — KirraBackup &amp; Sync end-user guide</h2>
<p><b>One app for backup + sync.</b> Standalone on this PC (folder, another disk, external USB, another computer, network share, cloud remote) — no VM, LXC or KirraNAS needed. Add KirraNAS servers optionally for reporting.</p>
<img class="helpimg" src="__HELP_IMG_OVERVIEW__" alt="Overview dashboard screenshot (sample data)">
<p class="muted">Screenshot: Overview (sample data). Widgets, connected servers &amp; shares, Essential Eight backup evidence.</p>
<ol>
<li><b>Connect a destination first:</b> Cloud &amp; Shares → Cloud remotes (pick type, enter details, 1️⃣ Test, 2️⃣ Add remote — shares list and appear in the left panel), or Connect a share (SMB/NFS/SFTP/WebDAV), or just Browse… a local/external folder.</li>
<li><b>Add a job:</b> Backup → Add job, or select a connected share/server in the left panel → ⚙ Configure backup. Browse… source and destination — no path typing needed.</li>
<li><b>Dry-run first</b> — shows exactly what would copy/delete, copies nothing.</li>
<li><b>Run now</b> — a shell window opens at the bottom with live progress (next Help topic).</li>
<li><b>Schedule</b> daily/hourly/weekly/interval. Closing the browser never stops backups; the background service + tray keep running.</li>
<li><b>Edit anytime:</b> ✏ Edit on any backup job / sync pair changes name, source, destination, type, schedule and rclone options in place — same job, history kept, no duplicate.</li>
<li><b>rclone options:</b> grouped plain-English checkboxes on every job form (e.g. skip existing, keep going past errors, refresh timestamps, create empty folders, show progress, transfers/checkers/bandwidth/retries). The exact flags show in the shell command when the job runs.</li>
</ol>
<p><b>Safety:</b> Incremental/Sync never deletes. Mirror deletes extras, always asks first, and mirror to a whole drive/share root is blocked — pick a sub-folder. Dashboard is this-PC only (127.0.0.1:8766); never port-forward it.</p>
</div></section>
<section class="panel" data-tab="help" data-sub="Run + shell progress"><div class="card"><h2>Run now, Dry-run and the shell window</h2>
<img class="helpimg" src="__HELP_IMG_SHELL__" alt="Sync pair running with bottom shell progress window screenshot (sample data)">
<p class="muted">Screenshot: Sync pair + bottom shell window (sample data).</p>
<p>Press <b>▶ Run now</b> or <b>Dry-run</b> on any backup job / sync pair. You get an instant confirmation (“Run started…”) and a <b>shell window opens at the bottom</b>:</p>
<ul>
<li><b>rclone shell</b> — when rclone is installed it does the heavy lifting (local, share and cloud alike); its live progress lines stream into the window.</li>
<li><b>Kirra shell</b> — if rclone is not on the PC, the built-in Kirra copy engine runs instead and logs COPY / SKIP / DELETE lines the same way.</li>
<li>Progress bar + % + current file on the job card and in the shell header; <b>− minimise</b> to keep watching the page, <b>× close</b> when done — the job keeps running either way.</li>
<li>Finished = green ✅ summary (files copied/skipped/deleted, duration). Failed = red 🔴 plain-English reason in the shell, on the card, and in ⭐ Agent Actions.</li>
<li>Reopen the last run's log anytime with <b>🖥 Shell</b> on the job card.</li>
</ul>
<p><b>Mirror warning:</b> Mirror deletes extra files at the destination. Dry-run shows every WOULD DELETE line first. Mirror to a drive root (e.g. <code>D:\</code>) or share root is blocked — use a sub-folder like <code>D:\KirraBackup-Sync</code>.</p>
</div></section>
<section class="panel" data-tab="help" data-sub="Cloud & shares"><div class="card"><h2>Cloud remotes, network shares, backup servers</h2>
<img class="helpimg" src="__HELP_IMG_CLOUD__" alt="Cloud remotes connection form screenshot (sample data)">
<p class="muted">Screenshot: Cloud remotes (sample data).</p>
<ul>
<li><b>Cloud remotes (rclone):</b> name + type (SMB/SFTP/WebDAV/S3/B2/Drive/OneDrive/Dropbox/Box/pCloud) → that type's fields appear → 1️⃣ Test connection → 2️⃣ Add remote. Shares/folders list with 📁 Browse; connected shares stay in the left panel + Overview. 👁 eye shows/hides every password.</li>
<li><b>Connect a share:</b> SMB / NFS / SFTP / WebDAV — 1️⃣ Test, 2️⃣ Connect, status light 🟢🟡🔴⚪. Configured shares appear in every Browse… picker.</li>
<li><b>Backup servers:</b> connect an existing Duplicati (:8200) or UrBackup (:55414) server — Test uses its real API login, then Connect/save.</li>
<li><b>Edit / Delete</b> on every remote, share, KirraNAS and backup server. Delete removes only the connection — no files or backups are deleted.</li>
<li>Select any left-panel share/server → same ⚙ Configure backup window (source, destination, engine, type, schedule).</li>
</ul>
</div></section>
<section class="panel" data-tab="help" data-sub="Agent Actions graph"><div class="card"><h2>⭐ Agent Actions — visual dashboard + log</h2>
<img class="helpimg" src="__HELP_IMG_ACTIONS__" alt="Agent Actions visual graph dashboard screenshot (sample data)">
<p class="muted">Screenshot: Agent Actions graphs (sample data).</p>
<p>Donut = done / warning / error mix, bars = actions per day (last 7 days), job bars = last progress per job. Below the graphs is the visual log: plain-English headline first, expandable tech detail. ⚠ Action Needed (floating dock + menu) counts failed connections/jobs needing you.</p>
</div></section>
<section class="panel" data-tab="help" data-sub="KirraNAS, token, TOTP"><div class="card"><h2>KirraNAS servers, agent token, TOTP security</h2>
<ul>
<li><b>Add KirraNAS:</b> KirraNAS Servers → Add KirraNAS — name, address, secret key from KirraNAS portal → Settings → Security → Agent keys. 🔌 Test before connecting; status light + green tray dot when connected. Multiple KirraNAS supported, each with its own key; disconnect/remove/edit anytime.</li>
<li><b>Integrations → ⭐ Main settings:</b> this PC's agent token (show/copy/hide, Generate NEW revokes old) — paste into KirraNAS/KirraWatch so they trust this PC's reports.</li>
<li><b>Settings → Security:</b> TOTP 2FA (authenticator app), Require TOTP “Confirm it's you” for token view/generate. Secrets are stored protected and never shown in lists.</li>
<li>Backups never wait on reporting — if a KirraNAS is offline, the backup still runs and the failure is logged.</li>
</ul>
</div></section>
<section class="panel" data-tab="help" data-sub="Windows agent"><div class="card"><h2>Windows agent — Setup EXE / MSI only</h2>
<p>Install KirraBackup &amp; Sync on each Windows PC from the <b>Setup EXE</b> (recommended) or <b>MSI</b> in Integrations → Agent download, verify the SHA-256 shown, then connect with the Agent URL + existing agent token. No kit, portable or script download is offered.</p>
</div></section>
<section class="panel" data-tab="help" data-sub="Troubleshooting"><div class="card"><h2>Troubleshooting (plain English)</h2>
<ul>
<li><b>Run shows nothing?</b> Fixed in 0.3.5: Run confirms instantly and the bottom shell window streams progress. If the shell says “Blocked”, read its red line — e.g. mirror to a drive root needs a sub-folder destination.</li>
<li><b>Destination not reachable:</b> plug in the external drive / turn on the other computer, check the share name, then 🔌 Test destination. Marked external drive refused = wrong USB drive.</li>
<li><b>Secret key rejected:</b> create a fresh Agent key in KirraNAS portal → Settings → Security, paste it in KirraNAS Servers → Edit, Test again.</li>
<li><b>rclone not found:</b> jobs fall back to the Kirra shell for local/share folders; cloud remotes need rclone installed (or rclone.exe bundled beside the kit).</li>
<li><b>“charmap codec can't decode” error?</b> Fixed in 0.3.8: rclone shell output is read as UTF-8, so Bengali/Unicode filenames and stray bytes no longer crash a run (odd bytes show as � in the log).</li>
<li><b>Tray icon missing:</b> click the <b>^</b> overflow arrow near the clock and drag the KirraBackup icon out — Windows hides new tray icons there.</li>
<li><b>Dashboard won't open:</b> the background service serves 127.0.0.1:8766. Reinstall/upgrade over the old version (config/jobs in %ProgramData%\KirraBackup are kept), then open from the tray or Start menu.</li>
</ul>
<p class="muted">Concept, idea and project management — Rasel Mahmud. MIT © Rasel Mahmud. LAN/localhost only, never port-forward.</p>
</div></section>
<section class="panel" data-tab="settings" data-sub="General"><div class="card"><h2>Settings — General</h2>
<div id="engine" class="muted"></div>
<p class="muted">Dashboard is this-PC only (127.0.0.1:8766). Closing the browser never stops backups — background service + tray keep running.</p></div></section>
<section class="panel" data-tab="settings" data-sub="Security"><div class="card"><h2>🔐 Settings — Security</h2>
<div id="secstatus" class="muted"></div>
<h3>TOTP 2FA (authenticator app) — same as KirraWatch / KirraNAS</h3>
<button onclick="totpSetup()">Set up TOTP</button>
<div id="totpsetup" class="muted"></div>
<label>6-digit code<input id="totpcode" inputmode="numeric" placeholder="123456"></label>
<button onclick="totpEnable()">Enable 2FA</button>
<button onclick="totpDisable()">Disable 2FA</button>
<label><input type="checkbox" id="reqtotp" style="width:auto"> Require TOTP (Confirm it's you) for privileged actions — agent token view/generate</label>
<button onclick="saveReqTotp()">Save</button><div id="secmsg" class="muted"></div>
<p class="muted">Secret keys/tokens are stored protected in %ProgramData%\KirraBackup and never displayed in lists. Usernames case-insensitive where a login is used; passwords/TOTP codes stay exact.</p></div></section>
<section class="panel" data-tab="settings" data-sub="👥 Users"><div class="card"><h2>👥 Settings — Users &amp; roles</h2>
<p class="muted">Every account that can sign in here, labelled by <b>Source</b> so SSO and app-only users are never confused:
<span class="badge" style="background:#1e3a5f;color:#fff;border-radius:999px;padding:1px 9px">KirraNAS SSO</span> managed in KirraNAS (password/role/access changed there, not here),
<span class="badge" style="background:#1e7a46;color:#fff;border-radius:999px;padding:1px 9px">App-only</span> KirraBackup &amp; Sync-only login (editable here),
<span class="badge" style="background:#b8860b;color:#fff;border-radius:999px;padding:1px 9px">Host-PAM</span> host Linux account (no host-PAM sign-in here, so none appear).
The same username may appear once per source.</p>
<p><label>Show source <select id="userSourceFilter" onchange="renderUsers()" style="width:auto">
<option value="">All sources</option><option value="kirranas-sso">KirraNAS SSO</option>
<option value="app-only">App-only</option><option value="host-pam">Host-PAM</option></select></label>
<span id="userSourceCounts" class="muted"></span></p>
<div id="userList" class="muted">Loading…</div>
<h3>Change app-only password</h3>
<p class="muted">Only for the <b>App-only</b> login. KirraNAS SSO passwords are changed in KirraNAS.</p>
<label>Current password<input id="ucCurrent" type="password" autocomplete="current-password"></label>
<label>New password (14+ passphrase best)<input id="ucPass" type="password" autocomplete="new-password" oninput="ucMeter()"></label>
<div class="muted" id="ucMeter" aria-live="polite">Password strength: —</div>
<label>Confirm new password<input id="ucPass2" type="password" autocomplete="new-password"></label>
<button onclick="changeOwnPassword()">Change password</button> <span id="ucMsg" class="muted"></span>
<p class="muted">🛡️ Essential Eight password tips: long unique passphrase (14+), never reuse or share it, password manager, MFA/passkey where offered. Strength is checked on this device only; very weak passwords are blocked, Fair is warned but allowed.</p>
</div></section>
<section class="panel" data-tab="help" data-sub="About"><div class="card" id="help-about"><h2>About KirraBackup &amp; Sync</h2><p>Version <b>0.3.8</b> · Build 0.3.8</p><p>Concept, idea and project management — <b>Rasel Mahmud</b> (founder). Developers: Ashi and Arizrah. MIT © Rasel Mahmud. Copyright contact: <a href="mailto:KirraSyncAU@gmail.com">KirraSyncAU@gmail.com</a>.</p><p>🌐 GitHub: <a href="https://github.com/KirraSyncAU/KirraBackup-Sync" target=_blank rel=noopener>github.com/KirraSyncAU/KirraBackup-Sync</a><br>🏢 KirraSyncAU: <a href="https://github.com/KirraSyncAU" target=_blank rel=noopener>github.com/KirraSyncAU</a><br>📦 Releases / updates: <a href="https://github.com/KirraSyncAU/KirraBackup-Sync/releases" target=_blank rel=noopener>github.com/KirraSyncAU/KirraBackup-Sync/releases</a><br>📜 Changelog: <a href="https://github.com/KirraSyncAU/KirraBackup-Sync/blob/main/CHANGELOG.md" target=_blank rel=noopener>CHANGELOG.md</a><br>🐛 Report an issue: <a href="https://github.com/KirraSyncAU/KirraBackup-Sync/issues" target=_blank rel=noopener>github.com/KirraSyncAU/KirraBackup-Sync/issues</a></p><p><button type=button onclick="kirraCopySysInfo('KirraBackup &amp; Sync','0.3.8',this)">Copy system info</button> <span class=muted>Version, host, browser and timezone only — no passwords, tokens or secrets.</span></p><p class=muted>One app, standalone or embedded in KirraNAS (Default-section app; installing is the user's choice). LAN/localhost only behind the KirraNAS Gatekeeper HTTPS front door — never port-forward the plain HTTP port. Upstream engines (rclone, Duplicati, UrBackup) are credited and remain under their own licences.</p><script>function kirraCopySysInfo(app,ver,btn){const info=[app+' '+ver,'Build: '+ver,'Host: '+location.host,'Browser: '+navigator.userAgent,'Platform: '+(navigator.platform||''),'Language: '+navigator.language,'Screen: '+screen.width+'x'+screen.height,'Timezone: '+(Intl.DateTimeFormat().resolvedOptions().timeZone||''),'Copied: '+new Date().toISOString(),'(no passwords, tokens or secrets included)'].join('\n');const done=()=>{if(btn){btn.textContent='Copied system info';setTimeout(()=>btn.textContent='Copy system info',2000)}};const showBox=()=>{let ta=document.getElementById('kirraSysInfoBox');if(!ta){ta=document.createElement('textarea');ta.id='kirraSysInfoBox';ta.readOnly=true;ta.rows=8;ta.style.width='100%';btn.parentNode.appendChild(ta)}ta.value=info;ta.select();try{document.execCommand('copy');done()}catch(e){}};if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(info).then(done).catch(()=>showBox())}else{showBox()}}</script></div></section>
</div></main>

<div id="cfgwin"><div class="box"><h2 id="cfgtitle">⚙ Configure backup</h2>
<p class="muted" id="cfgfor"></p>
<label>Job name<input id="cfgname" placeholder="Backup job name"></label>
<label>Source folder / file / rclone remote</label><div class="pathrow"><input id="cfgsrc" placeholder="C:\Users\Me\Documents"><button type="button" onclick="openBrowse('cfgsrc')">📁 Browse…</button></div>
<label>Destination (selected share / server — Browse to pick a folder inside)</label><div class="pathrow"><input id="cfgdst" placeholder="ip3:backup/pc"><button type="button" onclick="openBrowse('cfgdst')">📁 Browse…</button></div>
<label>Destination type <select id="cfgkind"><option value="cloud_remote">☁ Cloud / rclone remote share</option><option value="network_share">🌐 Network share / KirraNAS share</option><option value="other_computer">🖥 Another computer (network share)</option><option value="external_disk">🔌 External USB drive</option><option value="local_disk">💽 Another disk in this computer</option><option value="local_folder">📁 Folder on this computer</option></select></label>
<button type="button" onclick="testDest('cfgdst','cfgkind','cfgtest')">🔌 Test destination</button><div id="cfgtest" class="muted"></div>
<label>Engine <select id="cfgengine"><option value="rclone_versioned">☁ rclone versioned copy</option><option value="rclone_sync">🔄 rclone sync (mirror)</option><option value="duplicati">🔒 Duplicati — encrypted deduplicated</option><option value="urbackup">🖥 UrBackup — PC file + image</option></select></label>
<label>Backup type <select id="cfgmode"><option value="incremental">Incremental — never deletes (recommended)</option><option value="full">Full dated snapshot</option><option value="mirror">Mirror — deletes extras (confirm)</option></select></label>
<label><input type="checkbox" id="cfgenc" style="width:auto"> Encryption (crypt remote)</label>
<label>Retention days<input id="cfgret" type="number" value="30" min="1"></label>
<label>Schedule <select id="cfgsched"><option value="daily">Daily</option><option value="hourly">Hourly</option><option value="weekly">Weekly</option><option value="interval">Every N minutes</option><option value="manual">Manual only</option></select></label>
<label>Time<input id="cfgtime" type="time" value="02:00"></label>
<label>Every N minutes (interval schedule)<input id="cfginterval" type="number" value="30" min="5"></label>
<label>Schedule (cron)<input id="cfgcron" value="0 2 * * *"></label>
<div class="rcloneopts" id="cfgopts"></div>
<div id="cfgmsg" class="muted"></div>
<p><button id="cfgaddjob" onclick="cfgAdd('job')">＋ Add backup job</button>
<button id="cfgaddpair" onclick="cfgAdd('pair')">＋ Add as sync pair</button>
<button id="cfgsaveedit" style="display:none" onclick="cfgSaveEdit()">💾 Save edit (same job, history kept)</button>
<button onclick="closeCfg()">Cancel</button></p>
<p class="muted">Same Configure backup window for every connected share and every added KirraNAS server. Progress bar + Agent Actions log on every run; mirror only with explicit confirmation.</p>
</div></div>
<div id="picker"><div class="box"><h2>📁 Choose folder or file</h2><p class="muted">This PC · 🌐 connected network shares · ☁ rclone remotes — click to browse inside. Or type <code>\\server\share</code> / <code>remote:path</code> and press Go.</p>
<div class="pathrow"><input id="pickpath"><button onclick="loadBrowse(document.getElementById('pickpath').value)">Go</button></div>
<div id="picklist"></div><p><button onclick="pickCurrent()">✔ Use this folder</button>
<button onclick="newFolder()">＋ New folder here</button>
<button onclick="document.getElementById('picker').style.display='none'">Cancel</button></p></div></div>
<div id="confirm"><div class="box"><h2 id="ctitle">Confirm</h2><p id="cbody"></p>
<p><button id="cyes">Yes, continue</button><button onclick="closeConfirm(false)">Cancel</button></p></div></div>
<div id="shell" role="status" aria-live="polite"><div class="shead">
<span id="shelllight" class="light y"></span><b id="shelltitle">Shell</b>
<span id="shellpct" class="muted">0%</span>
<div class="bar run" id="shellbar"><i style="width:0%"></i></div>
<button type="button" onclick="toggleShellMin()" title="Minimise / restore">−</button>
<button type="button" onclick="closeShell()" title="Close (job keeps running)">×</button></div>
<pre id="shelllog"></pre><div class="sfoot" id="shellfoot"></div></div>
<div id="dock"><button onclick="toggleDockMenu()">☰ Menu</button><span id="dockstatus">⚠ 0</span>
<button onclick="scrollTo({top:0,behavior:'smooth'})">↑ Top</button></div>
<div id="dockmenu" style="display:none;position:fixed;right:16px;bottom:64px;z-index:51" class="card"></div>
<script>
const $=id=>document.getElementById(id);
const esc=t=>String(t??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const TABS=[['overview','Overview'],['backup','Backup'],['sync','Sync'],['cloud','Cloud & Shares'],
 ['servers','KirraNAS Servers'],['integrations','Integrations'],['actions','⭐ Agent Actions'],['help','Help?'],['settings','Settings']];
let curTab='overview',curSub={},S=null,REMOTES=[],selectedLeft='',cfgServerId='',leftCache='',ovCache='',cfgEdit=null;
let treeOpen={};try{treeOpen=JSON.parse(localStorage.getItem('kirrabackup-tree')||'{}')}catch(e){treeOpen={}}
function treeIsOpen(n){return treeOpen[n]!==false}
function toggleTree(n){treeOpen[n]=!treeIsOpen(n);try{localStorage.setItem('kirrabackup-tree',JSON.stringify(treeOpen))}catch(e){}
 leftCache='';renderLeft()}
let shellJobId='',shellName='',shellMin=false,shellDismissedRun='',shellLocalLines=[];
const saved=localStorage.getItem('kirrabackup-theme');if(saved){document.body.dataset.theme=saved;$('theme').value=saved}
$('theme').onchange=e=>{document.body.dataset.theme=e.target.value;localStorage.setItem('kirrabackup-theme',e.target.value)};
function subs(tab){return [...new Set([...document.querySelectorAll(`section[data-tab="${tab}"]`)].map(s=>s.dataset.sub))]}
function showTab(tab,sub){curTab=tab;const list=subs(tab);curSub[tab]=sub&&list.includes(sub)?sub:(curSub[tab]&&list.includes(curSub[tab])?curSub[tab]:list[0]);
 $('topnav').innerHTML=TABS.map(([t,n])=>`<button class="${t===curTab?'on':''}" onclick="showTab('${t}')">${n}</button>`).join('');
 $('submenu').innerHTML=list.map(s=>`<button class="${s===curSub[tab]?'on':''}" onclick="showTab('${tab}','${s}')">${s}</button>`).join('');
 leftCache='';renderLeft();
 document.querySelectorAll('section.panel').forEach(p=>p.classList.toggle('on',p.dataset.tab===tab&&p.dataset.sub===curSub[tab]));
 $('dockmenu').style.display='none';scrollTo({top:0})}
function toggleDockMenu(){const m=$('dockmenu');const need=S?neededList(S).length:0;
 m.innerHTML=`<button onclick="showTab('actions','Action Needed')">⚠ Action Needed (${need})</button><br>`+
  TABS.map(([t,n])=>`<button onclick="showTab('${t}')">${n}</button>`).join('<br>');
 m.style.display=m.style.display==='none'?'block':'none'}
let confirmCb=null;
function kwConfirm(title,body,cb){$('ctitle').textContent=title;$('cbody').textContent=body;confirmCb=cb;$('confirm').style.display='flex'}
function closeConfirm(v){$('confirm').style.display='none';const cb=confirmCb;confirmCb=null;if(cb)cb(v)}
$('cyes').onclick=()=>closeConfirm(true);

let allUsers=[];
function sourceBadge(u){const bg=u.source=='kirranas-sso'?'#1e3a5f':u.source=='host-pam'?'#b8860b':'#1e7a46';
 return `<span class="badge" style="background:${bg};color:#fff;border-radius:999px;padding:1px 9px" title="${esc(u.source_note||'')}">${esc(u.source_label||u.source)}</span>`}
function renderUsers(users){const el=$('userList');if(!el)return;if(users)allUsers=users;
 const f=($('userSourceFilter')||{}).value||'';
 const counts={};allUsers.forEach(u=>counts[u.source]=(counts[u.source]||0)+1);
 const c=$('userSourceCounts');if(c)c.textContent=`KirraNAS SSO: ${counts['kirranas-sso']||0} · App-only: ${counts['app-only']||0} · Host-PAM: ${counts['host-pam']||0}`;
 const shown=allUsers.filter(u=>!f||u.source==f);
 el.innerHTML='<table style="width:100%"><tr><th align=left>Username</th><th align=left>Role</th><th align=left>Source</th><th align=left>Status</th><th></th></tr>'+
 (shown.length?shown.map(u=>`<tr><td><b>${esc(u.username)}</b></td><td>${esc(u.role)}</td><td>${sourceBadge(u)}<div class="muted">${esc(u.source_note||'')}${u.last_seen?' Last seen '+esc(u.last_seen)+'.':''}</div></td><td>${u.disabled?'Disabled':'Active'}</td><td><span class="muted">${u.editable?'Managed here':'Managed in '+esc(u.managed_by)}</span></td></tr>`).join('')
 :'<tr><td colspan=5 class="muted">No users with this source yet.</td></tr>')+'</table>'}
async function loadUsers(){try{const d=await api('/api/users');
 if(d&&d.users)renderUsers(d.users);
 else if($('userList'))$('userList').textContent=(d&&d.error)||'Users list unavailable.';}catch(e){}}
function ucMeter(){const pw=$('ucPass').value;const el=$('ucMeter');if(!el)return;
 if(!pw){el.textContent='Password strength: —';return}
 const classes=[/[a-z]/,/[A-Z]/,/\d/,/[^A-Za-z0-9]/].filter(r=>r.test(pw)).length;
 let score=Math.min(pw.length,20)*2+classes*8+(pw.length>=14?10:0)+(pw.length>=20?6:0);
 const common=['password','welcome','admin','kirranas','kirra','backup','letmein','changeme'].includes(pw.toLowerCase().replace(/[\d\W_]+$/,''));
 if(common)score-=45;if(pw.length<8)score=Math.min(score,20);
 score=Math.max(0,Math.min(100,score));
 const label=score<35?'Weak':score<60?'Fair':score<82?'Strong':'Excellent';
 el.textContent=`Password strength: ${label} (${score}/100)`+(pw.length<14?' — 14+ passphrase is best.':'')+(common?' — common/weak password, choose something unique.':'')}
async function changeOwnPassword(){const msg=$('ucMsg');const pw=$('ucPass').value;
 if(pw!==$('ucPass2').value){msg.textContent='Passwords do not match.';return}
 const me=allUsers.find(u=>u.source=='app-only');
 const r=await fetch('/api/users',{method:'POST',headers:{'Content-Type':'application/json','X-KirraBackup':'1'},
  body:JSON.stringify({action:'change_password',username:me?me.username:'',
   current_password:$('ucCurrent').value,password:pw,confirm:$('ucPass2').value})});
 const d=await r.json();msg.textContent=d.message||d.error||'';
 if(d.ok){$('ucCurrent').value='';$('ucPass').value='';$('ucPass2').value='';ucMeter();
  if(d.users)renderUsers(d.users)}}
loadUsers();
async function api(p,body){const r=await fetch(p,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});return r.json()}
function light(st){return `<span class="light ${st==='connected'?'g':st==='failed'?'r':st==='testing'?'y':''}"></span>`}
function neededList(s){const out=[];
 (s.config.servers||[]).filter(x=>x.status==='failed').forEach(x=>out.push(`KirraNAS “${x.name}” connection failed — check address/secret key.`));
 Object.entries(s.state.jobs||{}).forEach(([id,st])=>{if(st.status==='error')out.push(`Job needs attention: ${st.result||id}`)});
 if(!(s.config.jobs||[]).length&&!(s.config.sync_pairs||[]).length)out.push('No backup job or sync pair yet — add one.');
 return out}
function engineLabel(j){const e=j.engine||'';
 if(e==='duplicati')return '🔒 Duplicati shell';if(e==='urbackup')return '🖥 UrBackup shell';
 if(e==='rclone_versioned'||e==='rclone_sync'||j.use_rclone==='always')return '☁ rclone shell';
 if(j.use_rclone==='never')return '🖥 Kirra shell';return (S&&S.rclone)?'☁ rclone shell':'🖥 Kirra shell (rclone not found)'}

const RCLONE_BOOL=[['progress','--progress','Progress & logging','Show live progress in the shell window',true],
['verbose','-v','Progress & logging','Verbose log — one line per file action',false],
['ignore_existing','--ignore-existing','Copy behaviour','Skip files already at destination, even if changed',false],
['update','--update','Copy behaviour','Only copy files newer than the destination copy',false],
['size_only','--size-only','Copy behaviour','Decide by file size only, ignore timestamps',false],
['checksum','--checksum','Copy behaviour','Compare by checksum/hash — slower, surest',false],
['refresh_times','--refresh-times','Copy behaviour','Refresh destination timestamps to match source',false],
['create_empty_src_dirs','--create-empty-src-dirs','Copy behaviour','Also create empty source folders at destination',false],
['ignore_errors','--ignore-errors','Errors & retries','Keep going past errors instead of stopping',false],
['fast_list','--fast-list','Performance','Faster listing on cloud remotes, uses more memory',false],
['check_first','--check-first','Performance','Check everything before copying anything',false]];
const RCLONE_VAL=[['transfers','--transfers','Performance','Files copied at once',4,'number'],
['checkers','--checkers','Performance','Folders checked at once',8,'number'],
['bwlimit','--bwlimit','Performance','Bandwidth limit e.g. 10M, 500k, off','','text'],
['tpslimit','--tpslimit','Performance','Transactions per second limit','','text'],
['retries','--retries','Errors & retries','Retry the whole run this many times',3,'number'],
['low_level_retries','--low-level-retries','Errors & retries','Retry each file operation',10,'number'],
['timeout','--timeout','Errors & retries','IO timeout e.g. 5m, 0 = off','','text'],
['contimeout','--contimeout','Errors & retries','Connect timeout e.g. 60s','','text'],
['max_transfer','--max-transfer','Limits & filters','Stop after transferring e.g. 10G','','text'],
['min_size','--min-size','Limits & filters','Skip files smaller than e.g. 1k','','text'],
['max_size','--max-size','Limits & filters','Skip files larger than e.g. 2G','','text'],
['max_age','--max-age','Limits & filters','Only files newer than e.g. 30d, 24h','','text'],
['min_age','--min-age','Limits & filters','Only files older than e.g. 7d','','text']];
function rcloneOptsHtml(px){let h='<details><summary><b>☁ rclone options</b> <span class="muted">— plain-English flags for this job (safe defaults ticked)</span></summary>';
 let group='';
 const head=g=>{if(g!==group){group=g;h+=`<div class="flaggroup">${g}</div><div class="flaggrid">`} };
 RCLONE_BOOL.forEach(([k,flag,g,label,def])=>{head(g);
  h+=`<label><input type="checkbox" id="${px}opt_${k}" ${def?'checked':''}> <span>${label} <code>${flag}</code></span></label>`});
 h+='</div>';group='';
 RCLONE_VAL.forEach(([k,flag,g,label,def,ty])=>{head(g);
  h+=`<label><span>${label} <code>${flag}</code></span> <input type="${ty}" id="${px}opt_${k}" value="${def}" placeholder="default"></label>`});
 h+=`</div><label>Exclude patterns, comma separated <code>--exclude</code><input id="${px}opt_exclude" placeholder="*.tmp, Thumbs.db"></label>
 <label>Custom extra flags (advanced, safe list only)<input id="${px}opt_custom" placeholder="--links --exclude *.log"></label>
 <p class="muted">Custom flags are checked before saving: delete/config/password/remote-control flags are blocked. Selected flags appear in the shell command on every run.</p></details>`;
 return h}
function renderRcloneOpts(){['j','p','u','s','cfg'].forEach(px=>{const el=$(px+'opts');if(el)el.innerHTML=rcloneOptsHtml(px)})}
function readRcloneOpts(px){const o={};
 RCLONE_BOOL.forEach(([k])=>{const i=$(px+'opt_'+k);o[k]=!!(i&&i.checked)});
 RCLONE_VAL.forEach(([k,,,,,ty])=>{const i=$(px+'opt_'+k);const v=i?i.value.trim():'';
  o[k]=ty==='number'?(v===''?null:+v):v});
 o.exclude=($(px+'opt_exclude')||{}).value||'';
 o.custom_flags=($(px+'opt_custom')||{}).value||'';return o}
function setRcloneOpts(px,job){const o=(job&&job.rclone_options)||{};
 RCLONE_BOOL.forEach(([k,,,,def])=>{const i=$(px+'opt_'+k);if(i)i.checked=k in o?!!o[k]:(k==='checksum'?!!(job&&job.checksum):def)});
 RCLONE_VAL.forEach(([k,,,,def])=>{const i=$(px+'opt_'+k);if(i)i.value=(k in o&&o[k]!==null&&o[k]!==undefined)?o[k]:((job&&job[k])||def)});
 const ex=$(px+'opt_exclude');if(ex)ex.value=Array.isArray(o.exclude)?o.exclude.join(', '):(o.exclude||((job&&job.exclude)||[]).join(', '));
 const cu=$(px+'opt_custom');if(cu)cu.value=o.custom_flags||''}
function flagsSummary(j){const o=j.rclone_options||{};const out=[];
 RCLONE_BOOL.forEach(([k,flag])=>{if(k in o?o[k]:(k==='progress'))out.push(flag)});
 RCLONE_VAL.forEach(([k,flag,,,,def])=>{const v=k in o?o[k]:j[k];
  if(v!==undefined&&v!==null&&v!==''&&String(v)!==String(def))out.push(flag+' '+v)});
 if(o.custom_flags)out.push(o.custom_flags);
 return out.join(' ')||'defaults'}
function jobCard(j,st,kind){const running=st.status==='running'||st.status==='dry-run';
 const lightCls=running?'y':st.status==='error'?'r':st.last_run?'g':'';
 return `<div class="card"><span class="light ${lightCls}"></span> <b>${esc(j.name)}</b> <span class="muted">${esc(j.mode)} · ${esc(j.schedule)} ${esc(j.time||'')} · ${engineLabel(j)}</span>
 <div class="muted">${esc(j.source)} → ${esc(j.destination)}</div>
 <div class="muted">rclone options: ${esc(flagsSummary(j))}</div>
 <div class="bar ${running?'run':''}" role="progressbar" aria-valuenow="${st.progress||0}"><i style="width:${st.progress||0}%"></i></div><div class="muted">${st.progress||0}%</div>
 <div class="muted"><b>${esc(st.status||'idle')}</b> ${st.progress||0}% ${esc(st.current||'')}<br>
 ${st.started_at?'Started: '+esc(st.started_at)+' · ':''}${st.finished_at?'Finished: '+esc(st.finished_at)+' · ':''}${st.duration_sec!=null?'Took '+st.duration_sec+'s · ':''}Last: ${esc(st.last_run||'never')}<br>
 ${esc(st.result||'')}<br>Next: ${esc(st.next_run||'—')}</div>
 <button ${running?'disabled':''} onclick="run('${kind}','${j.id}',0,'${esc(j.name)}')">${running?'⏳ Running…':'▶ Run now'}</button>
 <button ${running?'disabled':''} onclick="run('${kind}','${j.id}',1,'${esc(j.name)}')">Dry-run</button>
 <button onclick="openShell('${j.id}','${esc(j.name)}')">🖥 Shell</button>
 <button ${running?'disabled':''} onclick="editJob('${kind}','${j.id}')">✏ Edit</button>
 <button onclick="toggleJob('${kind}','${j.id}')">${j.enabled===false?'Resume':'Pause'}</button>
 <button onclick="delJob('${kind}','${j.id}')">${kind==='pair'?'🗑 Remove':'🗑 Remove'}</button></div>`}
function shareItems(){const cfg=(S&&S.config)||{},out=[],seen=new Set();
 const add=(label,path,status,kind,serverId)=>{const k=(kind||'')+'|'+path+'|'+(serverId||'');
  if(!path||seen.has(k))return;seen.add(k);out.push({label,path,status:status||'',kind:kind||'share',server_id:serverId||''})};
 (cfg.remote_shares||[]).forEach(x=>add((x.remote?x.remote+': ':'')+(x.name||x.path),x.path,x.status,'remote'));
 (cfg.shares||[]).forEach(x=>add(((x.type||'share').toUpperCase()+' '+(x.host||x.path)),x.path,x.status,'share'));
 const covered=new Set((cfg.remote_shares||[]).map(x=>x.remote));
 REMOTES.forEach(r=>{const n=typeof r==='string'?r:r.name,t=typeof r==='string'?'':(r.type||'');
  if(n&&!covered.has(n))add(n+':'+(t?' ('+t+')':''),n+':','','remote')});
 return out}
function serverItems(){const cfg=(S&&S.config)||{};
 const nas=(cfg.servers||[]).map(x=>{
  const host=(x.url||'').replace(/^https?:\/\//,'').split(':')[0].split('/')[0];
  return {label:x.name,path:host?'\\\\'+host:'',status:x.status||'disconnected',kind:'server',server_id:x.id,url:x.url||''}});
 const bs=(cfg.backup_servers||[]).map(x=>({label:x.name+' ('+(x.type==='duplicati'?'Duplicati':'UrBackup')+')',
  path:x.url||'',status:x.status||'disconnected',kind:'backupserver',server_id:x.id,url:x.url||'',engine:x.type}));
 return nas.concat(bs)}
function leftBtn(x){const key=x.kind+'|'+x.path+'|'+(x.server_id||'');
 return `<button type="button" class="leftitem ${selectedLeft===key?'sel':''}" data-item="${encodeURIComponent(JSON.stringify(x))}" onclick="selectLeft(this)">${light(x.status)} ${x.kind==='server'?'🖥':x.kind==='remote'?'☁':'🌐'} <b>${esc(x.label)}</b><small>${esc(x.path)}${x.status?' · '+esc(x.status):''}</small></button>`}

function remoteTree(){const cfg=(S&&S.config)||{},map=new Map();
 const get=n=>{if(!map.has(n))map.set(n,{name:n,type:'',shares:[],status:''});return map.get(n)};
 REMOTES.forEach(r=>{const n=typeof r==='string'?r:r.name;if(!n)return;
  const t=get(n);if(typeof r!=='string'&&r.type)t.type=r.type});
 (cfg.remote_shares||[]).forEach(x=>{const n=x.remote||String(x.path||'').split(':')[0];if(!n)return;
  const t=get(n);if(x.type&&!t.type)t.type=x.type;
  if(!t.shares.some(y=>y.path===x.path))t.shares.push({name:x.name||x.path,path:x.path,status:x.status||''})});
 map.forEach(t=>{t.status=t.shares.some(x=>x.status==='connected')?'connected'
  :t.shares.some(x=>x.status==='failed')?'failed':''});
 return [...map.values()].sort((a,b)=>a.name.localeCompare(b.name))}
function treeActs(name,type,path,label,status){const item={label:label||(name+':'),path:path||(name+':'),
  status:status||'',kind:'remote',server_id:''};
 return `<div class="treeacts">
 <button title="Test connection + list shares" onclick="testRemote('${esc(name)}')">🔌 Test</button>
 <button title="Browse" onclick="browseRemote('${esc(path||(name+':'))}')">📁 Browse</button>
 <button title="Configure backup" data-item="${encodeURIComponent(JSON.stringify(item))}" onclick="selectLeft(this)">⚙ Configure</button>
 <button title="Edit remote" onclick="editRemote('${esc(name)}','${esc(type||'')}')">✏ Edit</button>
 <button title="Delete remote (no files deleted)" onclick="deleteRemote('${esc(name)}')">🗑 Delete</button></div>`}
function remoteTreeHtml(){const tree=remoteTree();
 if(!tree.length)return '<p class="muted">None yet — Cloud &amp; Shares → Test → ＋ Add remote; it appears here, expand it to see its shares.</p>';
 return tree.map(t=>{const open=treeIsOpen(t.name);
  const parent={label:t.name+':',path:t.name+':',status:t.status,kind:'remote',server_id:''};
  const kids=t.shares.length?t.shares.map(x=>{
   const item={label:t.name+': '+(x.name||x.path),path:x.path,status:x.status||'',kind:'remote',server_id:''};
   const key='remote|'+x.path+'|';
   return `<button type="button" class="leftitem ${selectedLeft===key?'sel':''}" data-item="${encodeURIComponent(JSON.stringify(item))}" onclick="selectLeft(this)">${light(x.status)} 🌐 <b>${esc(x.name||x.path)}</b><small>${esc(x.path)}${x.status?' · '+esc(x.status):''}</small></button>`
    +treeActs(t.name,t.type,x.path,item.label,x.status)}).join('')
   :'<p class="muted">No shares listed yet — 🔌 Test to list them.</p>';
  return `<div class="treeparent"><div class="treerow">
   <button type="button" class="treetoggle" title="${open?'Minimise':'Maximise'} ${esc(t.name)} shares" aria-expanded="${open}" onclick="toggleTree('${esc(t.name)}')">${open?'▾':'▸'}</button>
   <button type="button" class="leftitem ${selectedLeft==='remote|'+t.name+':|'?'sel':''}" data-item="${encodeURIComponent(JSON.stringify(parent))}" onclick="selectLeft(this)">${light(t.status)} ☁ <b>${esc(t.name)}:</b>${t.type?' <span class="muted">('+esc(t.type)+')</span>':''}<small>${t.shares.length} share(s)${t.status?' · '+esc(t.status):''} · ${open?'minimise ▾':'maximise ▸'}</small></button></div>
   ${treeActs(t.name,t.type,t.name+':',t.name+':',t.status)}
   ${open?`<div class="treechildren">${kids}</div>`:''}</div>`}).join('')}
function renderLeft(){const el=$('submenu');if(!el)return;
 const showShares=['overview','cloud','backup','sync'].includes(curTab);
 const showServers=['overview','servers','backup','sync','integrations'].includes(curTab);
 if(!showShares&&!showServers)return;
 const sh=shareItems(),sv=serverItems();let h='';
 if(showShares){const tree=remoteTree(),cfgSh=sh.filter(x=>x.kind==='share');
  h+=`<div class="leftsec">☁ Connected remotes (${tree.length})</div>`+remoteTreeHtml()
  +(cfgSh.length?`<div class="leftsec">🌐 Configured shares (${cfgSh.length})</div>`+cfgSh.map(leftBtn).join(''):'')}
 if(showServers)h+=`<div class="leftsec">🖥 Added KirraNAS servers (${sv.length})</div>`
  +(sv.length?sv.map(leftBtn).join(''):'<p class="muted">None yet — KirraNAS Servers → Add KirraNAS; added servers appear here.</p>');
 if(h===leftCache)return;leftCache=h;
 el.querySelectorAll('.leftpanel').forEach(n=>n.remove());
 const div=document.createElement('div');div.className='leftpanel';div.innerHTML=h;el.appendChild(div)}
function renderOverviewConnected(){const el=$('ovconnected');if(!el)return;
 const sh=shareItems(),sv=serverItems();
 const h=(sv.length?'<h3>🖥 KirraNAS servers</h3>'+sv.map(x=>`<div>${light(x.status)} <b>${esc(x.label)}</b> <span class="muted">${esc(x.url||x.path)} · ${esc(x.status)}</span> <button data-item="${encodeURIComponent(JSON.stringify(x))}" onclick="selectLeft(this)">⚙ Configure backup</button></div>`).join(''):'')
  +(remoteTree().length?'<h3>☁ Connected remotes</h3>'+remoteTree().map(t=>`<div>${light(t.status)} <b>${esc(t.name)}:</b>${t.type?' <span class="muted">('+esc(t.type)+')</span>':''} <span class="muted">${t.shares.length} share(s)</span> <button onclick="testRemote('${esc(t.name)}')">🔌 Test</button> <button onclick="browseRemote('${esc(t.name)}:')">📁 Browse</button> <button onclick="editRemote('${esc(t.name)}','${esc(t.type)}')">✏ Edit</button> <button onclick="deleteRemote('${esc(t.name)}')">🗑 Delete</button>`
   +t.shares.map(x=>`<div style="margin-left:22px">${light(x.status)} 🌐 <b>${esc(x.name||x.path)}</b> <code>${esc(x.path)}</code>${x.status?' <span class="muted">'+esc(x.status)+'</span>':''} <button data-item="${encodeURIComponent(JSON.stringify({label:t.name+': '+(x.name||x.path),path:x.path,status:x.status||'',kind:'remote',server_id:''}))}" onclick="selectLeft(this)">⚙ Configure backup</button> <button onclick="browseRemote('${esc(x.path)}')">📁 Browse</button></div>`).join('')+'</div>').join(''):'')
  ||'<p class="muted">No connected servers or shares yet — add a remote in Cloud &amp; Shares or a KirraNAS in KirraNAS Servers; they will show here and in the left panel.</p>';
 if(h!==ovCache){ovCache=h;el.innerHTML=h}}
function selectLeft(btn){const x=JSON.parse(decodeURIComponent(btn.dataset.item));
 selectedLeft=x.kind+'|'+x.path+'|'+(x.server_id||'');leftCache='';renderLeft();openCfg(x)}
function openCfg(x){cfgEdit=null;cfgServerId=x.server_id||'';
 $('cfgaddjob').style.display='';$('cfgaddpair').style.display='';$('cfgsaveedit').style.display='none';
 setRcloneOpts('cfg',null);
 $('cfgtitle').textContent='⚙ Configure backup — '+x.label;
 $('cfgfor').innerHTML=light(x.status)+' '+esc(x.kind==='server'?('KirraNAS server '+(x.url||'')):'Connected share')+' · <code>'+esc(x.path)+'</code>'+(x.status?' · '+esc(x.status):'')
  +(x.kind==='server'?'<br>Browse the destination to pick a share/folder on this KirraNAS.':x.kind==='backupserver'?'<br>Engine pre-selected for this backup server.':'');
 $('cfgname').value='Backup to '+x.label;
 $('cfgdst').value=x.path;
 $('cfgkind').value=x.kind==='remote'?'cloud_remote':'network_share';
 if(x.engine)$('cfgengine').value=x.engine;
 $('cfgtest').textContent='';$('cfgmsg').textContent='';
 $('cfgwin').style.display='flex'}
function closeCfg(){$('cfgwin').style.display='none'}
function editJob(kind,id){const pool=kind==='pair'?((S.config.sync_pairs)||[]):((S.config.jobs)||[]);
 const j=pool.find(x=>x.id===id);if(!j)return;
 cfgEdit={kind,id};cfgServerId=j.server_id||'';
 $('cfgtitle').textContent='✏ Edit '+(kind==='pair'?'sync pair':'backup job')+' — '+(j.name||'');
 $('cfgfor').textContent='Editing in place: same job, history and shell log kept, no duplicate. Change anything below, then Save edit.';
 $('cfgname').value=j.name||'';$('cfgsrc').value=j.source||'';$('cfgdst').value=j.destination||'';
 if(j.dest_kind)$('cfgkind').value=j.dest_kind;
 if(j.engine)$('cfgengine').value=j.engine;
 $('cfgmode').value=j.mode||'incremental';$('cfgenc').checked=!!j.encryption;
 $('cfgret').value=j.retention_days||30;$('cfgsched').value=j.schedule||'daily';
 $('cfgtime').value=j.time||'02:00';$('cfginterval').value=j.interval_minutes||30;
 $('cfgcron').value=j.cron||'0 2 * * *';setRcloneOpts('cfg',j);
 $('cfgtest').textContent='';$('cfgmsg').textContent='';
 $('cfgaddjob').style.display='none';$('cfgaddpair').style.display='none';
 $('cfgsaveedit').style.display='';$('cfgwin').style.display='flex'}
async function cfgSaveEdit(){if(!cfgEdit)return;const eng=$('cfgengine').value;
 let mode=$('cfgmode').value;if(eng==='rclone_sync')mode='mirror';
 const go=async cm=>{const payload={kind:cfgEdit.kind,id:cfgEdit.id,name:$('cfgname').value||'Backup job',
   source:$('cfgsrc').value,destination:$('cfgdst').value,dest_kind:$('cfgkind').value,
   engine:eng,mode,encryption:$('cfgenc').checked,retention_days:+$('cfgret').value||30,
   schedule:$('cfgsched').value,time:$('cfgtime').value,cron:$('cfgcron').value,
   interval_minutes:+$('cfginterval').value||30,server_id:cfgServerId,confirm_mirror:cm,
   rclone_options:readRcloneOpts('cfg')};
  const r=await api('/api/jobs/edit',payload);
  if(r.error){$('cfgmsg').textContent='🔴 '+r.error;return}
  const kind=cfgEdit.kind;cfgEdit=null;closeCfg();
  showTab(kind==='pair'?'sync':'backup',kind==='pair'?'Sync pairs':'Jobs');refresh()};
 if(mode==='mirror')kwConfirm('Mirror deletes extras','Mirror / rclone sync DELETES extra files at the destination. Continue?',v=>{if(v)go(true)});else go(false)}

async function cfgAdd(kind){const eng=$('cfgengine').value;
 let mode=$('cfgmode').value;if(eng==='rclone_sync')mode='mirror';
 if(eng==='rclone_versioned'&&mode==='incremental')mode='full';
 if(!$('cfgsrc').value.trim()||!$('cfgdst').value.trim()){
  $('cfgmsg').textContent='🔴 Pick a Source (Browse…) and a Destination share/folder first.';return}
 const go=async cm=>{const payload={name:$('cfgname').value||'Backup job',source:$('cfgsrc').value,
   destination:$('cfgdst').value,dest_kind:$('cfgkind').value,engine:eng,mode,
   encryption:$('cfgenc').checked,retention_days:+$('cfgret').value||30,
   schedule:$('cfgsched').value,time:$('cfgtime').value,cron:$('cfgcron').value,
   interval_minutes:+$('cfginterval').value||30,server_id:cfgServerId,confirm_mirror:cm,rclone_options:readRcloneOpts('cfg')};
  const r=await api(kind==='pair'?'/api/sync-pairs':'/api/jobs',payload);
  if(r.error){$('cfgmsg').textContent='🔴 '+r.error;return}
  closeCfg();showTab(kind==='pair'?'sync':'backup',kind==='pair'?'Sync pairs':'Jobs');refresh()};
 if(mode==='mirror')kwConfirm('Mirror deletes extras','Mirror / rclone sync DELETES extra files at the destination. Continue?',v=>{if(v)go(true)});else go(false)}
async function refresh(){try{const s=await api('/api/state');S=s;
 const servers=s.config.servers||[],conn=servers.filter(x=>x.status==='connected');
 const emb=s.config.embedded_nas;
 $('mode').textContent=emb?`🟢 Running inside KirraNAS (${emb.name}) — this NAS is auto-connected, no secret key needed`
   :conn.length?`🟢 Connected to ${conn.map(x=>x.name).join(', ')} — reporting backup/sync progress`
   :'Standalone on this PC — no VM, LXC or KirraNAS needed';
 const en=$('embeddednote');if(en)en.innerHTML=emb?`🟢 <b>This KirraNAS (${esc(emb.name)}) is already auto-connected</b> — see Added KirraNAS servers. Only use this form to add <b>another</b> KirraNAS (its address + secret key from that NAS).`:'';
 $('connlight').innerHTML=servers.length?`${light(conn.length?'connected':'failed')} ${conn.length}/${servers.length} KirraNAS connected`:'';
 $('engine').textContent='Version '+(s.version||'')+' · rclone: '+(s.rclone||'not found — built-in copy engine for local folders')+' · service: '+(s.service?'running':'dashboard only');
 const jobs=s.config.jobs||[],pairs=s.config.sync_pairs||[];
 const running=Object.values(s.state.jobs||{}).filter(x=>x.status==='running').length;
 $('widgets').innerHTML=[['Backup jobs',jobs.length],['Sync pairs',pairs.length],
  ['KirraNAS connected',conn.length+' / '+servers.length],['Running now',running],
  ['⚠ Action Needed',neededList(s).length]]
  .map(([n,v])=>`<div class="card"><div class="muted">${n}</div><div class="big">${v}</div></div>`).join('');
 const e8=[['Regular backups',jobs.length+pairs.length>0],['Scheduled',[...jobs,...pairs].some(j=>j.schedule!=='manual')],
  ['Versioned / encrypted',jobs.some(j=>j.mode==='full')],['Off-site copy',conn.length>0],
  ['Restore tested',false]];
 $('e8').innerHTML=e8.map(([n,ok])=>`<div>${ok?'🟢':'🔴'} ${n}</div>`).join('')+
  `<div class="bar"><i style="width:${e8.filter(x=>x[1]).length*20}%"></i></div><div class="muted">${e8.filter(x=>x[1]).length*20}% E8 ready (evidence seen, not a maturity score)</div>`;
 const srvHtml=servers.length?servers.map(x=>`<div class="card">${light(x.status)} <b>${esc(x.name)}</b>
  <span class="muted">${esc(x.url)} · ${esc(x.status||'disconnected')}${x.embedded?' · auto-connected (embedded, no secret key)':''}${x.last_seen?' · last seen '+esc(x.last_seen):''}${x.error?' · '+esc(x.error):''}</span><br>
  <button onclick="serverAction('test','${x.id}')">🔌 Test</button>
  ${x.embedded?'':x.status==='connected'?`<button onclick="serverAction('disconnect','${x.id}')">⏏ Disconnect</button>`
    :`<button onclick="serverAction('connect','${x.id}')">🟢 Connect</button>`}
  ${x.embedded?'':`<button onclick="editServer('${x.id}')">✏ Edit</button>
  <button onclick="removeServer('${x.id}','${esc(x.name)}')">🗑 Delete</button>`}
  <button data-item="${encodeURIComponent(JSON.stringify(serverItems().find(y=>y.server_id===x.id)||{label:x.name,path:'',status:x.status||'',kind:'server',server_id:x.id,url:x.url||''}))}" onclick="selectLeft(this)">⚙ Configure backup</button></div>`).join('')
  :'<p class="muted">No KirraNAS added yet — standalone mode. Add one in “Add KirraNAS”.</p>';
 $('servers').innerHTML=srvHtml;$('ovservers').innerHTML=srvHtml;
 $('pserver').innerHTML=servers.length?servers.map(x=>`<option value="${x.id}">${esc(x.name)}</option>`).join('')
  :'<option value="">No KirraNAS — standalone (external drive / other computer / share)</option>';
 $('jobs').innerHTML=jobs.length?jobs.map(j=>jobCard(j,s.state.jobs[j.id]||{},'job')).join(''):'No jobs yet — add one.';
 $('pairs').innerHTML=pairs.length?pairs.map(j=>jobCard(j,s.state.jobs[j.id]||{},'pair')).join(''):'No sync pairs yet — add one.';
 const runningJob=[...(s.config.jobs||[]),...(s.config.sync_pairs||[])]
  .find(j=>{const st=s.state.jobs[j.id]||{};return (st.status==='running'||st.status==='dry-run')&&st.run_id!==shellDismissedRun});
 if(runningJob&&shellJobId!==runningJob.id){shellJobId=runningJob.id;shellName=runningJob.name;shellLocalLines=[]}
 renderActionGraph(s);
 $('actions').innerHTML=(s.state.agent_actions||[]).slice(0,30).map(a=>`<details><summary>${a.status==='error'?'🔴':a.status==='warning'?'🟡':'🟢'} <b>${esc(a.headline)}</b> <span class="muted">${esc(a.time)}</span></summary><div class="muted">${esc(a.status)} ${esc(a.detail||'')}</div></details>`).join('')||'Nothing yet.';
 renderShell();
 const need=neededList(s);
 $('needed').innerHTML=need.length?need.map(n=>`<p>⚠ ${esc(n)}</p>`).join(''):'<p class="ok">✔ Nothing needs attention.</p>';
 $('dockstatus').textContent='⚠ '+need.length;
 $('mainstatus').innerHTML=`${light(conn.length?'connected':servers.length?'failed':'')} Service: ${s.service?'🟢 running':'dashboard only'} · Dashboard: 127.0.0.1:8766 (this PC only) · Agent ID: ${esc(s.config.agent_id||'—')} · Agent token: ${s.config.agent_token?'set (***)':'not generated yet'} · KirraNAS: ${conn.length}/${servers.length} connected`;
 $('intservers').innerHTML=srvHtml;
 const eng=[['rclone_versioned','☁ rclone versioned','Cloud sync with dated versions kept'],['rclone_sync','🔄 rclone sync','Mirror to cloud / NAS share'],['duplicati','🔒 Duplicati','Encrypted deduplicated backup'],['urbackup','🖥 UrBackup','PC file + image backup']];
 $('unifiedcards').innerHTML=eng.map(([k,n,desc])=>`<div class="card"><b>${n}</b> <span class="muted">${jobs.filter(j=>j.engine===k).length} jobs</span><div class="muted">${desc}</div></div>`).join('');
 const uj=jobs.filter(j=>j.engine);
 $('unifiedjobs').innerHTML=uj.length?uj.map(j=>jobCard(j,s.state.jobs[j.id]||{},'job')).join(''):'No unified jobs yet — add one below.';
 $('e8b').innerHTML=$('e8').innerHTML;
 const sh=s.config.shares||[];
 renderOverviewConnected();renderLeft();
 const bsl=s.config.backup_servers||[];
 $('bslist').innerHTML=bsl.length?bsl.map(x=>`<div class="card">${light(x.status)} <b>${esc(x.name)}</b> <span class="muted">${x.type==='duplicati'?'🔒 Duplicati':'🖥 UrBackup'} · ${esc(x.url)} · ${esc(x.status||'')}${x.detail?' · '+esc(x.detail):''}${x.error?' · '+esc(x.error):''}</span><br>
  <button onclick="bsAction('connect','${x.id}')">🔌 Test / Connect</button>
  ${x.status==='connected'?`<button onclick="bsAction('disconnect','${x.id}')">⏏ Disconnect</button>`:''}
  <button data-item="${encodeURIComponent(JSON.stringify(serverItems().find(y=>y.server_id===x.id&&y.kind==='backupserver')||{}))}" onclick="selectLeft(this)">⚙ Configure backup</button>
  <button onclick="editBackupServer('${x.id}')">✏ Edit</button>
  <button onclick="deleteBackupServer('${x.id}','${esc(x.name)}')">🗑 Delete</button></div>`).join('')
  :'None yet — test and connect one above.';
 $('configuredshares').innerHTML=sh.length?sh.map(x=>`<div>${light(x.status==='connected'?'connected':'failed')} <b>${esc(x.type.toUpperCase())}</b> ${esc(x.path)} <span class="muted">${esc(x.status||'')}</span> <button data-item="${encodeURIComponent(JSON.stringify({label:(x.type||'share').toUpperCase()+' '+(x.host||x.path),path:x.path,status:x.status||'',kind:'share',server_id:''}))}" onclick="selectLeft(this)">⚙ Configure backup</button> <button onclick="editShare('${x.id}')">✏ Edit</button> <button onclick="deleteShare('${x.id}','${esc(x.path)}')">🗑 Delete</button></div>`).join(''):'<p class="muted">No configured network shares yet — connect one above and it will be visible here and in Browse…</p>';
 const sec=s.config.security||{};
 $('secstatus').innerHTML='TOTP 2FA: '+(sec.totp_enabled?'🟢 enabled':'⚪ not enabled')+' · Require TOTP for privileged actions: '+(sec.require_totp_privileged?'on':'off');
 $('reqtotp').checked=!!sec.require_totp_privileged;
}catch(e){$('jobs').textContent='Service not reachable — start KirraBackup service.'}}
function openShell(id,name){shellJobId=id;shellName=name||shellName;shellMin=false;shellLocalLines=[];
 $('shell').style.display='block';$('shelllog').style.display='block';renderShell()}
function closeShell(){const st=S&&S.state.jobs[shellJobId];shellDismissedRun=(st&&st.run_id)||'';
 $('shell').style.display='none';shellJobId=''}
function toggleShellMin(){shellMin=!shellMin;$('shelllog').style.display=shellMin?'none':'block'}
function renderShell(){if(!shellJobId)return;
 const st=(S&&S.state.jobs[shellJobId])||{};
 const running=st.status==='running'||st.status==='dry-run';
 $('shell').style.display='block';
 $('shelllight').className='light '+(running?'y':st.status==='error'?'r':'g');
 $('shelltitle').textContent='🖥 '+(st.shell||'Shell')+' — '+(shellName||'job')+(st.dry_run?' (dry-run)':'');
 $('shellpct').textContent=(st.progress||0)+'% · '+(st.status||'starting');
 $('shellbar').className='bar'+(running?' run':'');
 $('shellbar').firstElementChild.style.width=(st.progress||0)+'%';
 const lines=(st.console||[]).map(x=>x.time+'  '+x.line);
 const all=shellLocalLines.concat(lines);
 const el=$('shelllog');const stick=el.scrollTop+el.clientHeight>=el.scrollHeight-30;
 el.textContent=all.length?all.join('\n'):'Waiting for first output…';
 if(stick)el.scrollTop=el.scrollHeight;
 $('shellfoot').textContent=(st.current||'')+(st.result?' · '+st.result:'')
  +(running?' · Closing this window does not stop the job.':'')}
async function run(kind,id,dry,name){openShell(id,name);
 shellLocalLines=['🟡 '+(dry?'Dry-run':'Run')+' requested: '+(name||id)+' — starting…'];renderShell();
 const r=await api('/api/run',{kind,id,dry:!!dry});
 shellLocalLines=[(r.ok?'🟢 ':'🔴 ')+(r.message||'')];await refresh();renderShell()}
function renderActionGraph(s){const el=$('actiongraph');if(!el)return;
 const acts=s.state.agent_actions||[];
 const done=acts.filter(a=>a.status==='done').length,
       warn=acts.filter(a=>a.status==='warning').length,
       err=acts.filter(a=>a.status==='error').length,
       total=Math.max(1,done+warn+err);
 const C=2*Math.PI*42,seg=(n,off,col)=>`<circle cx="55" cy="55" r="42" fill="none" stroke="${col}" stroke-width="16" stroke-dasharray="${n/total*C} ${C}" stroke-dashoffset="${-off/total*C}" transform="rotate(-90 55 55)"/>`;
 const donut=`<svg width="110" height="110" viewBox="0 0 110 110">${seg(done,0,'#4ade80')}${seg(warn,done,'#fbbf24')}${seg(err,done+warn,'#f87171')}<text x="55" y="52" text-anchor="middle" fill="currentColor" font-size="20" font-weight="800">${acts.length}</text><text x="55" y="68" text-anchor="middle" fill="currentColor" font-size="10">actions</text></svg>`;
 const days=[];for(let i=6;i>=0;i--){const d=new Date();d.setDate(d.getDate()-i);
  const key=d.toISOString().slice(0,10);
  days.push([d.toLocaleDateString(undefined,{weekday:'short'}),acts.filter(a=>(a.time||'').startsWith(key)).length])}
 const maxDay=Math.max(1,...days.map(x=>x[1]));
 const allJobs=[...(s.config.jobs||[]),...(s.config.sync_pairs||[])];
 const jobBars=allJobs.length?allJobs.map(j=>{const st=s.state.jobs[j.id]||{};
  return `<div class="muted">${st.status==='error'?'🔴':(st.status==='running'||st.status==='dry-run')?'🟡':st.last_run?'🟢':'⚪'} <b>${esc(j.name)}</b> ${st.progress||0}% ${esc(st.status||'idle')}</div><div class="bar ${(st.status==='running'||st.status==='dry-run')?'run':''}"><i style="width:${st.progress||0}%"></i></div>`}).join('')
  :'<p class="muted">No jobs yet.</p>';
 el.innerHTML=`<div class="graphgrid">
 <div class="card"><h3>Result mix</h3><div class="donut">${donut}<div class="legend">
 <div>🟢 Done <b>${done}</b></div><div>🟡 Warning <b>${warn}</b></div><div>🔴 Error <b>${err}</b></div>
 <div class="muted">Success ${Math.round(done/total*100)}% of logged actions</div></div></div></div>
 <div class="card"><h3>Actions — last 7 days</h3><div class="daybars">${days.map(([d,n])=>`<div class="daybar"><b>${n}</b><i style="height:${Math.max(3,n/maxDay*90)}px"></i>${d}</div>`).join('')}</div></div>
 <div class="card"><h3>Jobs — last progress</h3>${jobBars}</div></div>`}
async function loadAgentDownloads(){const el=$('agentdownloads');if(!el)return;try{const r=await fetch('/api/agent-downloads');const d=await r.json();let h='<table><tr><th>File</th><th>Version</th><th>Size</th><th>SHA-256</th><th>Download</th></tr>';for(const f of (d.files||[])){h+='<tr><td><b>'+esc(f.name)+'</b><br><span class="muted">'+esc(f.label)+' — '+esc(f.note)+'</span></td><td>'+esc(f.version)+'</td><td><small>'+(f.sha256?esc(f.sha256):'not hosted on this server yet — take the same Setup EXE/MSI from the GitHub release')+'</small></td><td>'+(f.available&&f.download_url?'<a href="'+esc(f.download_url)+'"><button type="button">⬇ Download</button></a>':'<span class="muted">not hosted here yet</span>')+'</td></tr>'}h+='</table><p class="muted">'+esc(d.note||'')+'</p>';el.innerHTML=h}catch(e){el.innerHTML='<p class="muted">Could not check this server for agent files — use the GitHub releases link below.</p>'}}
async function toggleJob(kind,id){await api('/api/toggle',{kind,id});refresh()}
function delJob(kind,id){kwConfirm('Remove?','Remove this '+(kind==='pair'?'sync pair':'backup job')+'? No files are deleted.',async v=>{if(v){await api('/api/delete-job',{kind,id});refresh()}})}
async function addJob(){const mode=$('jmode').value;
 const go=async cm=>{const r=await api('/api/jobs',{name:$('jname').value,source:$('jsrc').value,destination:$('jdst').value,dest_kind:$('jkind').value,
  mode,schedule:$('jsched').value,time:$('jtime').value,confirm_mirror:cm,rclone_options:readRcloneOpts('j')});if(r.error){alert(r.error);return}showTab('backup','Jobs');refresh()};
 if(mode==='mirror')kwConfirm('Mirror deletes extras','Mirror DELETES extra files at the destination. Continue?',v=>{if(v)go(true)});else go(false)}
async function addPair(){const mode=$('pmode').value;
 const go=async cm=>{const r=await api('/api/sync-pairs',{server_id:$('pserver').value,name:$('pname').value,
  source:$('psrc').value,destination:$('pdst').value,dest_kind:$('pkind').value,mode,schedule:$('psched').value,
  interval_minutes:+$('pinterval').value||30,confirm_mirror:cm,rclone_options:readRcloneOpts('p')});if(r.error){alert(r.error);return}showTab('sync','Sync pairs');refresh()};
 if(mode==='mirror')kwConfirm('Mirror deletes extras','Mirror DELETES extra files on the NAS. Continue?',v=>{if(v)go(true)});else go(false)}
async function testDest(pathId,kindId,outId){$(outId).textContent='🟡 Testing destination…';
 const r=await api('/api/test-destination',{path:$(pathId).value,kind:$(kindId).value});
 $(outId).textContent=r.message||r.error||''}
async function markDrive(){const r=await api('/api/mark-drive',{path:$('jdst').value,label:''});
 $('jtest').textContent=r.message||r.error||''}
async function testServer(){$('stest').textContent='🟡 Testing…';
 const r=await api('/api/servers/test',{url:$('surl').value,token:$('skey').value});
 $('stest').innerHTML=(r.ok?'🟢 ':'🔴 ')+esc(r.message||'');return r}
async function addServer(){const r=await api('/api/servers',{name:$('sname').value,url:$('surl').value,token:$('skey').value});
 $('skey').value='';$('stest').innerHTML=(r.ok?'🟢 ':'🔴 ')+esc(r.message||'Added.');
 showTab('servers','My KirraNAS servers');refresh()}
async function serverAction(action,id){await api('/api/servers/'+action,{id});refresh()}
function removeServer(id,name){kwConfirm('Remove KirraNAS?','Remove “'+name+'” from this app? No files on the NAS are deleted.',
 async v=>{if(v){await api('/api/servers/remove',{id});refresh()}})}
function shareForm(type){const f=$('shareform');
 const fields={smb:`<h3>SMB connection</h3><div class="pathrow"><input id="shhost" placeholder="Server IP e.g. 192.0.2.10"><input id="shuser" placeholder="Username"><span class="pwrow"><input id="shpass" type="password" placeholder="Password"><button type="button" class="eye" title="Show/hide" onclick="toggleEye(\'shpass\',this)">👁</button></span></div>`,
 nfs:`<h3>NFS connection</h3><div class="pathrow"><input id="shhost" placeholder="Server IP"><input id="shexport" placeholder="Export path e.g. /volume1/data"></div>`,
 sftp:`<h3>SFTP connection</h3><div class="pathrow"><input id="shhost" placeholder="Server IP/host"><input id="shuser" placeholder="Username"><span class="pwrow"><input id="shpass" type="password" placeholder="Password"><button type="button" class="eye" title="Show/hide" onclick="toggleEye(\'shpass\',this)">👁</button></span></div>`,
 webdav:`<h3>WEBDAV connection</h3><div class="pathrow"><input id="shhost" placeholder="URL https://…"><input id="shuser" placeholder="Username"><span class="pwrow"><input id="shpass" type="password" placeholder="Password"><button type="button" class="eye" title="Show/hide" onclick="toggleEye(\'shpass\',this)">👁</button></span></div>`};
 f.innerHTML=fields[type]+`<p><button onclick="testShareForm('${type}')">1️⃣ Test connection</button>
 <button onclick="connectShare('${type}')">2️⃣ Connect</button></p>`}
function shareData(type){return{type,host:($('shhost')||{}).value||'',username:($('shuser')||{}).value||'',
 password:($('shpass')||{}).value||'',export:($('shexport')||{}).value||''}}
async function testShareForm(type){$('shareresult').textContent='🟡 Testing…';
 const r=await api('/api/share/test',shareData(type));
 $('shareresult').innerHTML=(r.ok?'🟢 ':'🔴 ')+esc(r.message||'')}
async function connectShare(type){const r=await api('/api/share/connect',shareData(type));
 $('shareresult').innerHTML=(r.ok?'🟢 ':'🔴 ')+esc(r.message||'');refresh()}
async function removeShare(id){await api('/api/share/remove',{id});refresh()}
function toggleEye(id,btn){const i=$(id);if(!i)return;const show=i.type==='password';i.type=show?'text':'password';btn.textContent=show?'🙈':'👁';btn.title=show?'Hide':'Show'}
const REMOTE_FIELDS={smb:[['host','Server IP/host e.g. 192.0.2.10','text'],['user','Username','text'],['pass','Password','password'],['domain','Domain (optional)','text']],
sftp:[['host','Server IP/host','text'],['port','Port (22)','text'],['user','Username','text'],['pass','Password','password'],['key_file','Key file path (optional, instead of password)','text']],
webdav:[['url','URL https://…','text'],['user','Username','text'],['pass','Password','password'],['vendor','Vendor: other / nextcloud / owncloud','text']],
s3:[['provider','Provider: AWS / Minio / …','text'],['access_key_id','Access key ID','text'],['secret_access_key','Secret access key','password'],['region','Region e.g. ap-southeast-2','text'],['endpoint','Endpoint (optional)','text']],
b2:[['account','Account ID / key ID','text'],['key','Application key','password']],
drive:[],onedrive:[],dropbox:[],box:[],pcloud:[]};
function remoteForm(){const t=$('remotetype').value,f=REMOTE_FIELDS[t]||[];
 $('remotefields').innerHTML=f.length?f.map(([k,ph,ty])=>ty==='password'
  ?`<div class="pwrow"><input id="rf_${k}" type="password" placeholder="${ph}" autocomplete="off"><button type="button" class="eye" title="Show/hide" onclick="toggleEye('rf_${k}',this)">👁</button></div>`
  :`<input id="rf_${k}" placeholder="${ph}" autocomplete="off">`).join('')
  :'<p class="muted">☁ '+esc(t)+' signs in in your browser — no password typed here. Press 2️⃣ ＋ Add remote, finish sign-in in the Shell window, then ↻ Refresh + 🔌 Test to list its folders.</p>'}
function remoteData(){const t=$('remotetype').value,d={};
 (REMOTE_FIELDS[t]||[]).forEach(([k])=>{const i=$('rf_'+k);if(i&&i.value)d[k]=i.value});
 return{name:$('remotename').value.trim(),type:t,details:d}}
function renderRemoteShares(r){const sh=r.shares||[];
 $('remoteshares').innerHTML=sh.length?'<p><b>Shares / folders on this remote</b> — 📁 Browse to select a folder (fills Destination):</p>'
  +sh.map(x=>`<div>🌐 <b>${esc(x.name)}</b> <code>${esc(x.path)}</code> <button onclick="browseRemote('${esc(x.path)}')">📁 Browse</button> <button data-item="${encodeURIComponent(JSON.stringify({label:x.name,path:x.path,status:'connected',kind:'remote',server_id:''}))}" onclick="selectLeft(this)">⚙ Configure backup</button></div>`).join(''):''}
async function testRemoteForm(){$('remotemsg').textContent='🟡 Testing connection…';
 const r=await api('/api/remotes/test',remoteData());
 $('remotemsg').innerHTML=esc(r.message||'');renderRemoteShares(r)}
async function testRemote(name){$('remotename').value=name;$('remotemsg').textContent='🟡 Testing '+name+': …';
 const r=await api('/api/remotes/test',{name});
 $('remotemsg').innerHTML=esc(r.message||'');renderRemoteShares(r);loadRemotes();refresh()}
function browseRemote(path){pickTarget='udst';$('picker').style.display='flex';loadBrowse(path)}
async function addRemote(){$('remotemsg').textContent='🟡 Adding remote…';
 const r=await api('/api/remotes/add',remoteData());
 $('remotemsg').innerHTML=esc(r.message||'');renderRemoteShares(r);loadRemotes();refresh()}
async function addUnified(){const eng=$('uengine').value;
 const mode=eng==='rclone_versioned'?'full':eng==='rclone_sync'?'mirror':'incremental';
 const go=async cm=>{const r=await api('/api/jobs',{name:$('uname').value||'Unified backup job',source:$('usrc').value,
  destination:$('udst').value,engine:eng,mode,encryption:$('uenc').checked,
  retention_days:+$('uret').value||30,cron:$('ucron').value,schedule:'daily',time:$('utime').value,confirm_mirror:cm,rclone_options:readRcloneOpts('u')});
  $('umsg').textContent=r.error||'🟢 Job added.';refresh()};
 if(mode==='mirror')kwConfirm('Mirror deletes extras','rclone sync DELETES extra files at the destination. Continue?',v=>{if(v)go(true)});else go(false)}
async function installBundle(name){$('umsg').textContent='🟡 Installing '+name+' bundle…';
 const r=await api('/api/install-bundle',{name});$('umsg').innerHTML=(r.ok?'🟢 ':'🔴 ')+esc(r.message||'')}
async function addSyncJob(runNow){const mirror=$('smirror').checked||$('smode').value==='mirror';
 const days=[...document.querySelectorAll('#sdays input:checked')].map(x=>+x.value);
 const go=async cm=>{const r=await api('/api/sync-pairs',{name:'Sync job',source:$('ssrc').value,destination:$('sdst').value,
  mode:mirror?'mirror':$('smode').value,schedule:$('ssched').value,time:$('stime').value,cron:$('scron').value,days,confirm_mirror:cm,rclone_options:readRcloneOpts('s')});
  if(r.error){$('syncmsg').textContent='🔴 '+r.error;refresh();return}
  if(runNow&&r.id){$('syncmsg').textContent='🟢 Sync job added — starting now, watch the shell window at the bottom.';
   showTab('sync','Sync pairs');await run('pair',r.id,0,'Sync job')}
  else{$('syncmsg').textContent='🟢 Sync scheduled.';refresh()}};
 if(mirror)kwConfirm('Mirror deletes extras','Mirror DELETES files at destination that are gone from source. Continue?',v=>{if(v)go(true)});else go(false)}
function bsForm(){const t=$('bstype').value;
 $('bsuserrow').style.display=t==='urbackup'?'block':'none';
 $('bsurl').placeholder=t==='urbackup'?'http://192.0.2.20:55414':'http://192.0.2.20:8200'}
function bsData(){return{type:$('bstype').value,name:$('bsname').value,url:$('bsurl').value,
 username:$('bsuser').value,password:$('bspass').value}}
async function testBackupServer(){$('bsmsg').textContent='🟡 Testing connection…';
 const r=await api('/api/backup-servers/test',bsData());
 $('bsmsg').innerHTML=(r.ok?'🟢 ':'🔴 ')+esc(r.message||'')}
async function addBackupServer(){const r=await api('/api/backup-servers',bsData());
 $('bspass').value='';$('bsmsg').innerHTML=(r.ok?'🟢 ':'🔴 ')+esc(r.message||'');refresh()}
async function bsAction(action,id){const r=await api('/api/backup-servers/'+action,{id});
 $('bsmsg').innerHTML=esc((r&&r.message)||'');refresh()}
function deleteBackupServer(id,name){kwConfirm('Delete connection?','Delete the “'+name+'” connection from this app? No backups on that server are deleted.',
 async v=>{if(v){await api('/api/backup-servers/remove',{id});refresh()}})}
function editBackupServer(id){const x=((S.config.backup_servers)||[]).find(y=>y.id===id);if(!x)return;
 showTab('cloud','Backup servers');$('bstype').value=x.type;bsForm();
 $('bsname').value=x.name;$('bsurl').value=x.url;$('bsuser').value=x.username||'';$('bspass').value='';
 $('bsmsg').innerHTML='✏ Editing “'+esc(x.name)+'” — change details (password blank = keep saved), then <button onclick="saveEditBackupServer(\''+id+'\')">💾 Save edit + test</button>'}
async function saveEditBackupServer(id){const r=await api('/api/backup-servers/edit',{id,...bsData()});
 $('bspass').value='';$('bsmsg').innerHTML=(r.ok?'🟢 ':'🔴 ')+esc(r.message||'');refresh()}
function editRemote(name,type){showTab('cloud','Cloud remotes');
 $('remotename').value=name;if(type&&REMOTE_FIELDS[type])$('remotetype').value=type;remoteForm();
 $('remotemsg').innerHTML='✏ Editing remote <b>'+esc(name)+':</b> — enter the new connection details, 1️⃣ Test, then 2️⃣ ＋ Add remote to save the edit (same name updates it).'}
function deleteRemote(name){kwConfirm('Delete remote?','Delete rclone remote “'+name+':” and its left-panel shares? No files are deleted.',
 async v=>{if(v){const r=await api('/api/remotes/delete',{name});
  $('remotemsg').innerHTML=esc(r.message||'');loadRemotes();refresh()}})}
function editShare(id){const x=((S.config.shares)||[]).find(y=>y.id===id);if(!x)return;
 showTab('cloud','Connect a share');shareForm(x.type||'smb');
 if($('shhost'))$('shhost').value=x.host||'';if($('shuser'))$('shuser').value=x.username||'';
 if($('shexport'))$('shexport').value=x.export||'';
 $('shareresult').innerHTML='✏ Editing share '+esc(x.path)+' — change details (password blank = keep saved), then <button onclick="saveEditShare(\''+id+'\',\''+(x.type||'smb')+'\')">💾 Save edit</button>'}
async function saveEditShare(id,type){const r=await api('/api/share/edit',{id,...shareData(type)});
 $('shareresult').innerHTML=(r.ok?'🟢 ':'🔴 ')+esc(r.message||'');refresh()}
function deleteShare(id,path){kwConfirm('Delete share connection?','Delete the share connection “'+path+'”? No files are deleted.',
 async v=>{if(v){await api('/api/share/remove',{id});refresh()}})}
function editServer(id){const x=((S.config.servers)||[]).find(y=>y.id===id);if(!x)return;
 showTab('servers','Add KirraNAS');$('sname').value=x.name;$('surl').value=x.url;$('skey').value='';
 $('stest').innerHTML='✏ Editing “'+esc(x.name)+'” — change name/address (secret key blank = keep saved), then <button onclick="saveEditServer(\''+id+'\')">💾 Save edit + test</button>'}
async function saveEditServer(id){const r=await api('/api/servers/edit',
 {id,name:$('sname').value,url:$('surl').value,token:$('skey').value});
 $('skey').value='';$('stest').innerHTML=(r.ok?'🟢 ':'🔴 ')+esc(r.message||'');refresh()}
async function loadRemotes(){const r=await api('/api/remotes');REMOTES=r.remotes||[];renderLeft();renderOverviewConnected();
 $('remotes').innerHTML=r.remotes&&r.remotes.length?r.remotes.map(x=>{const n=typeof x==='string'?x:x.name,t=typeof x==='string'?'':(x.type||'');
  return `<div>☁ <b>${esc(n)}:</b>${t?' <span class="muted">('+esc(t)+')</span>':''} — use as <code>${esc(n)}:path</code>${x.source==='remembered'?' <span class="muted">('+(x.shares||0)+' share(s) remembered — 🔌 Test to reconnect, ✏ Edit to re-enter details)</span>':''}
  <button onclick="testRemote('${esc(n)}')">🔌 Test + list shares</button>
  <button onclick="browseRemote('${esc(n)}:')">📁 Browse</button>
  <button data-item="${encodeURIComponent(JSON.stringify({label:n+':',path:n+':',status:'',kind:'remote',server_id:''}))}" onclick="selectLeft(this)">⚙ Configure backup</button>
  <button onclick="editRemote('${esc(n)}','${esc(t)}')">✏ Edit</button>
  <button onclick="deleteRemote('${esc(n)}')">🗑 Delete</button></div>`}).join('')
  :esc(r.message||'No cloud remotes yet — pick a type below, enter details, Test, then Add remote.')}
async function testShare(){const r=await api('/api/browse',{path:$('sharepath').value});
 $('shareresult').innerHTML=r.error?'🔴 '+esc(r.error):'🟢 Share reachable: '+esc(r.path)}
let pickTarget=null,pickDir='';
async function openBrowse(id){pickTarget=id;$('picker').style.display='flex';await loadBrowse($(id).value||'')}
async function loadBrowse(path){$('picklist').innerHTML='<p class="muted">🟡 Loading '+(path?esc(path):'this PC, network shares, rclone remotes')+'…</p>';const r=await api('/api/browse',{path:path||''});
 if(r.error){$('picklist').innerHTML='<p class="warn">'+esc(r.error)+'</p>';return}
 pickDir=r.path||'';$('pickpath').value=pickDir;
 const enc=p=>encodeURIComponent(p);
 let h=r.parent!==null&&r.parent!==undefined?`<button type="button" class="entry" data-path="${enc(r.parent)}" onclick="loadBrowse(decodeURIComponent(this.dataset.path))">⬆ .. (up)</button>`:'';
 h+=(r.entries||[]).map(e=>e.dir
  ?`<button type="button" class="entry" data-path="${enc(e.path)}" onclick="loadBrowse(decodeURIComponent(this.dataset.path))">${e.kind==='share'?'🌐':e.kind==='remote'?'☁':'📁'} ${esc(e.name)}</button>`
  :`<button type="button" class="entry" data-path="${enc(e.path)}" onclick="pickFile(decodeURIComponent(this.dataset.path))">📄 ${esc(e.name)}</button>`).join('');
 $('picklist').innerHTML=(r.hint?'<p class="muted">'+esc(r.hint)+'</p>':'')+(h||'<p class="muted">Empty folder.</p>')}
function pickFile(path){$(pickTarget).value=path;$('picker').style.display='none'}
function pickCurrent(){if(pickDir){$(pickTarget).value=pickDir;$('picker').style.display='none'}}
async function newFolder(){const name=prompt('New folder name');if(!name||!pickDir)return;
 const r=await api('/api/mkdir',{parent:pickDir,name});
 if(r.error)alert(r.error);else loadBrowse(r.path)}
let shownToken='',tokenTimer=null;
async function agentToken(gen){const r=await api('/api/integrations/agent-token'+(gen?'/generate':''),{code:$('tokcode').value});
 if(!r.ok){$('tokenbox').textContent='🔴 '+(r.message||'');return}
 shownToken=r.agent_token;$('tokenbox').innerHTML='<code>'+esc(shownToken)+'</code><br>'+esc(r.message)+' Auto-hides in 60s.';
 clearTimeout(tokenTimer);tokenTimer=setTimeout(hideToken,60000);refresh()}
function hideToken(){shownToken='';$('tokenbox').textContent='Token hidden.'}
async function copyToken(){if(shownToken)await navigator.clipboard.writeText(shownToken)}
async function totpSetup(){const r=await api('/api/security/totp/setup',{});
 $('totpsetup').innerHTML=r.ok?('Secret (type into authenticator if no QR scan): <code>'+esc(r.secret)+'</code><br><code>'+esc(r.otpauth)+'</code><br>'+esc(r.message)):esc(r.message||'')}
async function totpEnable(){const r=await api('/api/security/totp/enable',{code:$('totpcode').value});
 $('secmsg').textContent=r.message||'';refresh()}
async function totpDisable(){const r=await api('/api/security/totp/disable',{code:$('totpcode').value});
 $('secmsg').textContent=r.message||'';refresh()}
async function saveReqTotp(){const r=await api('/api/security/require-totp',{enabled:$('reqtotp').checked,code:$('totpcode').value});
 $('secmsg').textContent=r.message||'';refresh()}
remoteForm();bsForm();renderRcloneOpts();loadRemotes();
(function(){const h=decodeURIComponent(location.hash.replace(/^#/,''));const parts=h.split('/');
 const tab=TABS.some(t=>t[0]===parts[0])?parts[0]:'overview';
 showTab(tab,parts[1]||undefined);
 if(parts[2]==='shell'&&parts[3]){shellJobId=parts[3];shellName='job'}})();
refresh();loadAgentDownloads();setInterval(refresh,1000);
</script></body></html>"""
