1:"$Sreact.fragment"
3:I[55964,["9114","static/chunks/9114-662a50985aeadc97.js","2034","static/chunks/2034-002613121ca5f31e.js","5964","static/chunks/5964-699f6d93891caba3.js","7177","static/chunks/app/layout-09f3112e1c972568.js"],"AppShellProvider"]
4:I[64897,["9114","static/chunks/9114-662a50985aeadc97.js","2034","static/chunks/2034-002613121ca5f31e.js","5964","static/chunks/5964-699f6d93891caba3.js","7177","static/chunks/app/layout-09f3112e1c972568.js"],"I18nClientBridge"]
5:I[57121,[],""]
6:I[74581,[],""]
7:I[61068,["9114","static/chunks/9114-662a50985aeadc97.js","2034","static/chunks/2034-002613121ca5f31e.js","5964","static/chunks/5964-699f6d93891caba3.js","7177","static/chunks/app/layout-09f3112e1c972568.js"],"default"]
8:I[67011,["9114","static/chunks/9114-662a50985aeadc97.js","8500","static/chunks/8500-f62a38ff68ab7f42.js","888","static/chunks/888-f07c513b58f02f95.js","2034","static/chunks/2034-002613121ca5f31e.js","5964","static/chunks/5964-699f6d93891caba3.js","1631","static/chunks/1631-d94aaae4f04a26fb.js","4580","static/chunks/4580-975ebe1f7b8e45c5.js","5455","static/chunks/5455-579020fc77ad31f2.js","9694","static/chunks/app/(workspace)/layout-c1c814b0175619e2.js"],"CapabilityAccessProvider"]
9:I[58034,["9114","static/chunks/9114-662a50985aeadc97.js","8500","static/chunks/8500-f62a38ff68ab7f42.js","888","static/chunks/888-f07c513b58f02f95.js","2034","static/chunks/2034-002613121ca5f31e.js","5964","static/chunks/5964-699f6d93891caba3.js","1631","static/chunks/1631-d94aaae4f04a26fb.js","4580","static/chunks/4580-975ebe1f7b8e45c5.js","5455","static/chunks/5455-579020fc77ad31f2.js","9694","static/chunks/app/(workspace)/layout-c1c814b0175619e2.js"],"default"]
a:I[91800,["9114","static/chunks/9114-662a50985aeadc97.js","8500","static/chunks/8500-f62a38ff68ab7f42.js","888","static/chunks/888-f07c513b58f02f95.js","2034","static/chunks/2034-002613121ca5f31e.js","5964","static/chunks/5964-699f6d93891caba3.js","1631","static/chunks/1631-d94aaae4f04a26fb.js","4580","static/chunks/4580-975ebe1f7b8e45c5.js","5455","static/chunks/5455-579020fc77ad31f2.js","9694","static/chunks/app/(workspace)/layout-c1c814b0175619e2.js"],"default"]
13:I[27123,[],"default",1]
:HL["/_next/static/media/22a5144ee8d83bca-s.p.woff2","font",{"crossOrigin":"","type":"font/woff2"}]
:HL["/_next/static/media/5c0c2bcbaa4149ca-s.p.woff2","font",{"crossOrigin":"","type":"font/woff2"}]
:HL["/_next/static/css/c156fcdda3522e6b.css","style"]
:HL["/_next/static/css/147d80366a1c5ac3.css","style"]
2:T479,
    (function() {
      try {
        const stored = localStorage.getItem('deeptutor-theme');

        document.documentElement.classList.remove('dark', 'theme-glass', 'theme-snow');

        if (stored === 'dark') {
          document.documentElement.classList.add('dark');
        } else if (stored === 'glass') {
          document.documentElement.classList.add('dark', 'theme-glass');
        } else if (stored === 'snow') {
          document.documentElement.classList.add('theme-snow');
        } else if (stored === 'light') {
          // already clean
        } else {
          // No stored preference: Default (snow) for light systems,
          // Dark for prefers-color-scheme: dark.
          if (window.matchMedia('(prefers-color-scheme: dark)').matches) {
            document.documentElement.classList.add('dark');
            localStorage.setItem('deeptutor-theme', 'dark');
          } else {
            document.documentElement.classList.add('theme-snow');
            localStorage.setItem('deeptutor-theme', 'snow');
          }
        }
      } catch (e) {
        /* localStorage may be disabled */
      }
    })();
  0:{"P":null,"c":["","settings","agents","claude-code"],"q":"","i":false,"f":[[["",{"children":["(utility)",{"children":["settings",{"children":["agents",{"children":["claude-code",{"children":["__PAGE__",{}]}]}]}]}]},"$undefined","$undefined",16],[["$","$1","c",{"children":[[["$","link","0",{"rel":"stylesheet","href":"/_next/static/css/c156fcdda3522e6b.css","precedence":"next","crossOrigin":"$undefined","nonce":"$undefined"}],["$","link","1",{"rel":"stylesheet","href":"/_next/static/css/147d80366a1c5ac3.css","precedence":"next","crossOrigin":"$undefined","nonce":"$undefined"}]],["$","html",null,{"lang":"en","suppressHydrationWarning":true,"data-scroll-behavior":"smooth","className":"__variable_8eaea4 __variable_c19f6d","children":[["$","head",null,{"children":["$","script",null,{"dangerouslySetInnerHTML":{"__html":"$2"},"suppressHydrationWarning":true}]}],["$","body",null,{"className":"font-sans bg-[var(--background)] text-[var(--foreground)]","suppressHydrationWarning":true,"children":["$","$L3",null,{"children":[["$","$L4",null,{"children":["$","$L5",null,{"parallelRouterKey":"children","error":"$undefined","errorStyles":"$undefined","errorScripts":"$undefined","template":["$","$L6",null,{}],"templateStyles":"$undefined","templateScripts":"$undefined","notFound":[[["$","title",null,{"children":"404: This page could not be found."}],["$","div",null,{"style":{"fontFamily":"system-ui,\"Segoe UI\",Roboto,Helvetica,Arial,sans-serif,\"Apple Color Emoji\",\"Segoe UI Emoji\"","height":"100vh","textAlign":"center","display":"flex","flexDirection":"column","alignItems":"center","justifyContent":"center"},"children":["$","div",null,{"children":[["$","style",null,{"dangerouslySetInnerHTML":{"__html":"body{color:#000;background:#fff;margin:0}.next-error-h1{border-right:1px solid rgba(0,0,0,.3)}@media (prefers-color-scheme:dark){body{color:#fff;background:#000}.next-error-h1{border-right:1px solid rgba(255,255,255,.3)}}"}}],["$","h1",null,{"className":"next-error-h1","style":{"display":"inline-block","margin":"0 20px 0 0","padding":"0 23px 0 0","fontSize":24,"fontWeight":500,"verticalAlign":"top","lineHeight":"49px"},"children":404}],["$","div",null,{"style":{"display":"inline-block"},"children":["$","h2",null,{"style":{"fontSize":14,"fontWeight":400,"lineHeight":"49px","margin":0},"children":"This page could not be found."}]}]]}]}]],[]],"forbidden":"$undefined","unauthorized":"$undefined"}]}],["$","$L7",null,{}]]}]}]]}]]}],{"children":[["$","$1","c",{"children":[null,["$","$L8",null,{"children":["$","$L9",null,{"area":"utility","children":["$","$La",null,{"children":["$","$L5",null,{"parallelRouterKey":"children","error":"$undefined","errorStyles":"$undefined","errorScripts":"$undefined","template":["$","$L6",null,{}],"templateStyles":"$undefined","templateScripts":"$undefined","notFound":[[["$","title",null,{"children":"404: This page could not be found."}],["$","div",null,{"style":"$0:f:0:1:0:props:children:1:props:children:1:props:children:props:children:0:props:children:props:notFound:0:1:props:style","children":["$","div",null,{"children":[["$","style",null,{"dangerouslySetInnerHTML":{"__html":"body{color:#000;background:#fff;margin:0}.next-error-h1{border-right:1px solid rgba(0,0,0,.3)}@media (prefers-color-scheme:dark){body{color:#fff;background:#000}.next-error-h1{border-right:1px solid rgba(255,255,255,.3)}}"}}],"$Lb","$Lc"]}]}]],[]],"forbidden":"$undefined","unauthorized":"$undefined"}]}]}]}]]}],{"children":["$Ld",{"children":["$Le",{"children":["$Lf",{"children":["$L10",{},null,false,null]},null,false,"$@11"]},null,false,"$@11"]},null,false,null]},null,false,null]},null,false,null],"$L12",false]],"m":"$undefined","G":["$13",[]],"S":true,"h":null,"s":"$undefined","l":"$undefined","p":"$undefined","d":"$undefined","b":"VrZPIgCD6P9E9I6bkdznR"}
14:I[78616,[],"ClientSegmentRoot"]
15:I[36153,["9114","static/chunks/9114-662a50985aeadc97.js","8500","static/chunks/8500-f62a38ff68ab7f42.js","2766","static/chunks/2766-15778f137ee7c3ad.js","2034","static/chunks/2034-002613121ca5f31e.js","5964","static/chunks/5964-699f6d93891caba3.js","8375","static/chunks/8375-79ce170c1de0291a.js","2321","static/chunks/2321-a68f76aa7fc7da9b.js","8645","static/chunks/app/(utility)/settings/layout-d9c942a0de425218.js"],"default"]
17:I[61304,[],"ClientPageRoot"]
18:I[16279,["9114","static/chunks/9114-662a50985aeadc97.js","6772","static/chunks/6772-6ab7d52e557b4a22.js","7310","static/chunks/app/(utility)/settings/agents/claude-code/page-788965b8de11ba8b.js"],"default"]
1b:I[90484,[],"OutletBoundary"]
1c:"$Sreact.suspense"
1f:I[90484,[],"ViewportBoundary"]
21:I[90484,[],"MetadataBoundary"]
b:["$","h1",null,{"className":"next-error-h1","style":"$0:f:0:1:0:props:children:1:props:children:1:props:children:props:children:0:props:children:props:notFound:0:1:props:children:props:children:1:props:style","children":404}]
c:["$","div",null,{"style":"$0:f:0:1:0:props:children:1:props:children:1:props:children:props:children:0:props:children:props:notFound:0:1:props:children:props:children:2:props:style","children":["$","h2",null,{"style":"$0:f:0:1:0:props:children:1:props:children:1:props:children:props:children:0:props:children:props:notFound:0:1:props:children:props:children:2:props:children:props:style","children":"This page could not be found."}]}]
d:["$","$1","c",{"children":[null,["$","$L14",null,{"Component":"$15","slots":{"children":["$","$L5",null,{"parallelRouterKey":"children","error":"$undefined","errorStyles":"$undefined","errorScripts":"$undefined","template":["$","$L6",null,{}],"templateStyles":"$undefined","templateScripts":"$undefined","notFound":"$undefined","forbidden":"$undefined","unauthorized":"$undefined"}]},"serverProvidedParams":{"params":{},"promises":["$@16"]}}]]}]
e:["$","$1","c",{"children":[null,["$","$L5",null,{"parallelRouterKey":"children","error":"$undefined","errorStyles":"$undefined","errorScripts":"$undefined","template":["$","$L6",null,{}],"templateStyles":"$undefined","templateScripts":"$undefined","notFound":"$undefined","forbidden":"$undefined","unauthorized":"$undefined"}]]}]
f:["$","$1","c",{"children":[null,["$","$L5",null,{"parallelRouterKey":"children","error":"$undefined","errorStyles":"$undefined","errorScripts":"$undefined","template":["$","$L6",null,{}],"templateStyles":"$undefined","templateScripts":"$undefined","notFound":"$undefined","forbidden":"$undefined","unauthorized":"$undefined"}]]}]
10:["$","$1","c",{"children":[["$","$L17",null,{"Component":"$18","serverProvidedParams":{"searchParams":{},"params":"$d:props:children:1:props:serverProvidedParams:params","promises":["$@19","$@1a"]}}],null,["$","$L1b",null,{"children":["$","$1c",null,{"name":"Next.MetadataOutlet","children":"$@1d"}]}]]}]
1e:[]
11:"$W1e"
12:["$","$1","h",{"children":[null,["$","$L1f",null,{"children":"$L20"}],["$","div",null,{"hidden":true,"children":["$","$L21",null,{"children":["$","$1c",null,{"name":"Next.Metadata","children":"$L22"}]}]}],["$","meta",null,{"name":"next-size-adjust","content":""}]]}]
16:"$d:props:children:1:props:serverProvidedParams:params"
19:{}
1a:"$d:props:children:1:props:serverProvidedParams:params"
20:[["$","meta","0",{"charSet":"utf-8"}],["$","meta","1",{"name":"viewport","content":"width=device-width, initial-scale=1"}]]
23:I[86869,[],"IconMark"]
1d:null
22:[["$","title","0",{"children":"DeepTutor"}],["$","meta","1",{"name":"description","content":"Agent-native intelligent learning companion"}],["$","link","2",{"rel":"icon","href":"/favicon-16x16.png","sizes":"16x16","type":"image/png"}],["$","link","3",{"rel":"icon","href":"/favicon-32x32.png","sizes":"32x32","type":"image/png"}],["$","link","4",{"rel":"apple-touch-icon","href":"/apple-touch-icon.png"}],["$","$L23","5",{}]]
