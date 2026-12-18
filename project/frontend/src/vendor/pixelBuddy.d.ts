import type { ComponentType } from "react";

export interface PixelBuddyProps {
  role: "orchestrator" | "blind" | "spec" | "whitebox" | "verifier" | "bug";
  action?: "idle" | "walk" | "talk" | "think" | "alarm" | "celebrate";
  say?: string;
  scale?: number;
  facing?: "left" | "right";
  typeSpeed?: number;
  label?: string;
  className?: string;
}

declare const PixelBuddy: ComponentType<PixelBuddyProps>;
export default PixelBuddy;
