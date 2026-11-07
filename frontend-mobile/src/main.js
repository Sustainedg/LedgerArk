// AI生成
import { createApp } from 'vue'
import { createPinia } from 'pinia'
import Vant from 'vant'
import router from './router'
import App from './App.vue'
import 'vant/lib/index.css'
// 规范 token 必须先于组件/页面样式加载（NIH-260）
import '@/styles/tokens.css'
import '@/styles/main.css'

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(Vant)
app.mount('#app')