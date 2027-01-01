import { createApp } from "vue";
import { createPinia } from "pinia";
import App from "./presentation/App.vue";
import { router } from "./router";
import { useUiStore } from "./application/stores/ui";
import "./styles/main.css";
import "./styles/theme.css";

const app = createApp(App);
const pinia = createPinia();
app.use(pinia);
app.use(router);
const ui = useUiStore();
ui.initTheme();
app.mount("#app");
