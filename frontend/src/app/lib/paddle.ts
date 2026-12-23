/* Paddle.js, loaded only when someone can buy. Card details go to Paddle, never to this app. */
export interface PaddleApi {
  Environment: { set: (env: string) => void };
  Initialize: (options: { token: string; eventCallback: (e: { name: string }) => void }) => void;
  Checkout: { open: (options: object) => void };
}
declare global { interface Window { Paddle?: PaddleApi } }
let paddle: Promise<PaddleApi> | null = null;
export function loadPaddle(): Promise<PaddleApi> {
  paddle ??= new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://cdn.paddle.com/paddle/v2/paddle.js";
    script.onload = () => (window.Paddle ? resolve(window.Paddle) : reject(new Error("Paddle.js loaded without Paddle")));
    script.onerror = () => { paddle = null; reject(new Error("Paddle.js didn't load")); };
    document.head.append(script);
  });
  return paddle;
}
