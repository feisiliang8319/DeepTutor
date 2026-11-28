1:"$Sreact.fragment"
3:I[55964,["9114","static/chunks/9114-662a50985aeadc97.js","2034","static/chunks/2034-002613121ca5f31e.js","5964","static/chunks/5964-699f6d93891caba3.js","7177","static/chunks/app/layout-09f3112e1c972568.js"],"AppShellProvider"]
4:I[64897,["9114","static/chunks/9114-662a50985aeadc97.js","2034","static/chunks/2034-002613121ca5f31e.js","5964","static/chunks/5964-699f6d93891caba3.js","7177","static/chunks/app/layout-09f3112e1c972568.js"],"I18nClientBridge"]
5:I[57121,[],""]
6:I[74581,[],""]
7:I[61068,["9114","static/chunks/9114-662a50985aeadc97.js","2034","static/chunks/2034-002613121ca5f31e.js","5964","static/chunks/5964-699f6d93891caba3.js","7177","static/chunks/app/layout-09f3112e1c972568.js"],"default"]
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
  0:{"rsc":["$","$1","c",{"children":[[["$","link","0",{"rel":"stylesheet","href":"/_next/static/css/c156fcdda3522e6b.css","precedence":"next"}],["$","link","1",{"rel":"stylesheet","href":"/_next/static/css/147d80366a1c5ac3.css","precedence":"next"}]],["$","html",null,{"lang":"en","suppressHydrationWarning":true,"data-scroll-behavior":"smooth","className":"__variable_8eaea4 __variable_c19f6d","children":[["$","head",null,{"children":["$","script",null,{"dangerouslySetInnerHTML":{"__html":"$2"},"suppressHydrationWarning":true}]}],["$","body",null,{"className":"font-sans bg-[var(--background)] text-[var(--foreground)]","suppressHydrationWarning":true,"children":["$","$L3",null,{"children":[["$","$L4",null,{"children":["$","$L5",null,{"parallelRouterKey":"children","template":["$","$L6",null,{}]}]}],["$","$L7",null,{}]]}]}]]}]]}],"isPartial":false,"staleTime":300,"varyParams":null,"buildId":"VrZPIgCD6P9E9I6bkdznR"}
