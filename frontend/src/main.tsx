import { createRoot } from "react-dom/client";
import "./generated.css";
import { App } from "./App";

createRoot(document.getElementById("root") as HTMLElement).render(<App />);
