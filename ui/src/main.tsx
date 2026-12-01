import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { defaultSource } from "./data";
import "./styles.css";

const root = document.getElementById("root");
if (!root) throw new Error("no #root element");
createRoot(root).render(
  <StrictMode>
    <App source={defaultSource()} demo={import.meta.env.VITE_DATA === "snapshot"} />
  </StrictMode>,
);
