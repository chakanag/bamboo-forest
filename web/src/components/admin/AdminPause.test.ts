/** 관리자 화면: 이야기를 쓴 사람의 쓰기를 멈추고, 목록에서 다시 풉니다. */

import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ADMIN_TOKEN_STORAGE_KEY } from "@/lib/admin";
import AdminClient from "./AdminClient";

const at = "2026-12-29T00:00:00Z";
const pause = { id: "pause_1", note: "괴롭힘", by: "관리자", created_at: at, until: "2027-01-05T00:00:00Z" };
const star = {
  id: "post_a", content: "별 글", created_at: at, status: "active", location: "live",
  views: 0, recommendations: 0, reports: 1, score: 0, ttl_seconds: 60,
};
const story = { id: "reply_b", star_id: "post_a", content: "나쁜 이야기", created_at: at, reports: 0, status: "active" };

let root: Root;
let host: HTMLElement;
let calls: string[];

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
  calls = [];
  let pauses: unknown[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const path = new URL(url, "http://x").pathname.replace(/^.*\/api\/v1\/admin/, "");
    const method = init.method ?? "GET";
    calls.push(`${method} ${path} ${init.body ?? ""}`.trim());
    const reply = (body: unknown, status = 200) =>
      new Response(status === 204 ? null : JSON.stringify(body), { status });
    if (path === "/session") return reply({ name: "관리자", expires_at: at });
    if (path === "/stars") return reply({ stars: [star], total: 1, page: 1, per_page: 20 });
    if (path === "/stars/post_a/replies") return reply([story]);
    if (path.endsWith("/pause-author")) {
      pauses = [pause];
      return reply(pause, 201);
    }
    if (method === "DELETE") {
      pauses = [];
      return reply(null, 204);
    }
    if (path === "/pauses") return reply(pauses);
    return reply({ detail: "시험에 없는 요청" }, 404);
  });
  window.sessionStorage.setItem(ADMIN_TOKEN_STORAGE_KEY, "adm");
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});

afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  window.sessionStorage.clear();
  vi.unstubAllGlobals();
});

const buttons = (text: string) =>
  [...host.querySelectorAll("button")].filter((b) => b.textContent === text);
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)); });
async function click(text: string, index = 0) {
  await act(async () => buttons(text)[index].click());
  await settle();
}
async function fill(label: string, value: string) {
  const field = host.querySelector(`[aria-label="${label}"]`) as HTMLInputElement | HTMLSelectElement;
  const proto = Object.getPrototypeOf(field);
  await act(async () => {
    Object.getOwnPropertyDescriptor(proto, "value")!.set!.call(field, value);
    field.dispatchEvent(new Event(field.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
  });
}

it("이야기에서 쓰기를 멈추고 목록에서 푼다", async () => {
  await act(async () => root.render(createElement(AdminClient)));
  await settle();
  await click("이야기 보기");
  expect(host.textContent).toContain("나쁜 이야기");
  await click("쓰기 멈춤", 1); // 0번은 별, 1번은 이야기
  await fill("멈출 기간", "30");
  await fill("이유 메모", " 괴롭힘 ");
  await click("멈추기");
  expect(calls).toContain(
    `POST /stars/post_a/replies/reply_b/pause-author ${JSON.stringify({ days: 30, note: "괴롭힘" })}`,
  );
  expect(host.textContent).toContain("걸려 있는 쓰기 멈춤");
  await click("풀기");
  expect(calls).toContain("DELETE /pauses/pause_1");
  expect(host.textContent).not.toContain("걸려 있는 쓰기 멈춤");
});
