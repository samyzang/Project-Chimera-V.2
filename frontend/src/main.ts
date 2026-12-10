import '@fontsource-variable/instrument-sans/wdth.css'
import '@fontsource-variable/jetbrains-mono/wght.css'
import './styles/tokens.css'
import './styles/base.css'
import './styles/surfaces.css'
import './styles/components.css'
import './styles/layout.css'
import './styles/screens.css'

import { createApp } from 'vue'
import App from './App.vue'
import { router } from './router'
import { applyStoredTheme } from './lib/theme'

applyStoredTheme()
createApp(App).use(router).mount('#app')
