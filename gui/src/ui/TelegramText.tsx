import { telegramNodes } from "../lib/telegram";

export function TelegramText({ html, className = "" }: { html: string; className?: string }) {
  return <div className={`tg ${className}`}>{telegramNodes(html)}</div>;
}
