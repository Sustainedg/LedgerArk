// AI生成
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import Vant from 'vant'
import router from './router'
import App from './App.vue'
import 'vant/lib/index.css'
import '@/styles/main.css'

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(Vant)
app.mount('#app')