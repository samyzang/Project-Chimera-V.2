import '@tabler/core/dist/css/tabler.min.css'
import './styles.css'

import { createApp } from 'vue'
import App from './App.vue'
import { router } from './router'
import { applyStoredTheme } from './lib/theme'

applyStoredTheme()
createApp(App).use(router).mount('#app')
