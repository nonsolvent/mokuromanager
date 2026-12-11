import { mount } from "svelte";
import "@fontsource/zen-kaku-gothic-new/400.css";
import "@fontsource/zen-kaku-gothic-new/500.css";
import "@fontsource/zen-kaku-gothic-new/700.css";
import "./app.css";
import App from "./App.svelte";
import "./lib/theme.svelte";

export default mount(App, { target: document.getElementById("app")! });
