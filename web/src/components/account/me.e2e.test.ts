/**
 * 켜 둔 API에 실제로 연결해 화면으로 가입·로그인·탈퇴까지 해 봅니다.
 *
 *   E2E_API_URL=http://localhost:8000 npx vitest run src/components/account/me.e2e.test.ts
 *
 * API는 기본 설정(PASSKEY_RP_ID=localhost, PASSKEY_ORIGINS=http://localhost:3000)이어야 합니다.
 * 패스키는 Node의 암호 기능으로 실제 서명하는 가짜 기기가 대신합니다.
 */
import { createHash, generateKeyPairSync, type KeyObject, randomBytes, sign } from "node:crypto";

import { act, createElement } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeAll, expect, it, vi } from "vitest";

const API = process.env.E2E_API_URL;

const sha = (data: Uint8Array | string) => createHash("sha256").update(data).digest();
const toBuffer = (b: Buffer) => new Uint8Array(b).buffer;

/** 이 테스트에 필요한 만큼의 CBOR */
function cbor(value: unknown): Buffer {
  const head = (major: number, n: number) =>
    n < 24 ? Buffer.from([(major << 5) | n]) : n < 256 ? Buffer.from([(major << 5) | 24, n]) : Buffer.from([(major << 5) | 25, n >> 8, n & 255]);
  if (typeof value === "number") return value >= 0 ? head(0, value) : head(1, -1 - value);
  if (typeof value === "string") return Buffer.concat([head(3, Buffer.byteLength(value)), Buffer.from(value)]);
  if (Buffer.isBuffer(value)) return Buffer.concat([head(2, value.length), value]);
  const map = value as Map<unknown, unknown>;
  return Buffer.concat([head(5, map.size), ...[...map].flatMap(([k, v]) => [cbor(k), cbor(v)])]);
}

class FakeDevice {
  keys = new Map<string, { key: KeyObject; handle: Buffer }>();
  private clientData(type: string, challenge: ArrayBuffer) {
    const c = Buffer.from(new Uint8Array(challenge)).toString("base64url");
    return Buffer.from(JSON.stringify({ type, challenge: c, origin: window.location.origin }));
  }
  create = async ({ publicKey }: { publicKey: PublicKeyCredentialCreationOptions }) => {
    const { privateKey, publicKey: pub } = generateKeyPairSync("ec", { namedCurve: "P-256" });
    const jwk = pub.export({ format: "jwk" });
    const id = randomBytes(16);
    const cose = new Map<number, unknown>([
      [1, 2],
      [3, -7],
      [-1, 1],
      [-2, Buffer.from(jwk.x!, "base64url")],
      [-3, Buffer.from(jwk.y!, "base64url")],
    ]);
    const authData = Buffer.concat([
      sha(publicKey.rp.id!),
      Buffer.from([0x5d, 0, 0, 0, 0]),
      Buffer.alloc(16),
      Buffer.from([0, 16]),
      id,
      cbor(cose),
    ]);
    this.keys.set(id.toString("base64url"), {
      key: privateKey,
      handle: Buffer.from(new Uint8Array(publicKey.user.id as ArrayBuffer)),
    });
    return {
      id: id.toString("base64url"),
      rawId: toBuffer(id),
      type: "public-key",
      response: {
        clientDataJSON: toBuffer(this.clientData("webauthn.create", publicKey.challenge as ArrayBuffer)),
        attestationObject: toBuffer(
          cbor(new Map<string, unknown>([["fmt", "none"], ["attStmt", new Map()], ["authData", authData]])),
        ),
      },
    };
  };
  get = async ({ publicKey }: { publicKey: PublicKeyCredentialRequestOptions }) => {
    const [id, { key, handle }] = [...this.keys][0];
    const clientData = this.clientData("webauthn.get", publicKey.challenge as ArrayBuffer);
    const authData = Buffer.concat([sha(publicKey.rpId!), Buffer.from([0x1d, 0, 0, 0, 0])]);
    return {
      id,
      rawId: toBuffer(Buffer.from(id, "base64url")),
      type: "public-key",
      response: {
        clientDataJSON: toBuffer(clientData),
        authenticatorData: toBuffer(authData),
        signature: toBuffer(sign("sha256", Buffer.concat([authData, sha(clientData)]), key)),
        userHandle: toBuffer(handle),
      },
    };
  };
}

const device = new FakeDevice();
let root: Root | null = null;

beforeAll(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  Object.defineProperty(navigator, "credentials", { value: device, configurable: true });
  vi.stubGlobal("PublicKeyCredential", {
    isUserVerifyingPlatformAuthenticatorAvailable: async () => true,
  });
  vi.spyOn(window, "confirm").mockReturnValue(true);
});

afterEach(async () => {
  await act(async () => root?.unmount());
  document.body.innerHTML = "";
});

/** 새 브라우저처럼: 모듈 상태와 저장소를 비우고 내 별 화면을 엽니다. */
async function openMe(storage: Record<string, string> = {}) {
  if (root) await act(async () => root?.unmount());
  document.body.innerHTML = "<div id='app'></div>";
  localStorage.clear();
  for (const [k, v] of Object.entries(storage)) localStorage.setItem(k, v);
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_API_URL", API!);
  const { default: MeClient } = await import("./MeClient");
  const { getApi } = await import("@/lib/api");
  return {
    api: getApi(),
    show: async () => {
      root = createRoot(document.getElementById("app")!);
      await act(async () => root!.render(createElement(MeClient)));
    },
  };
}

const text = () => document.body.textContent ?? "";

/** check가 통과할 때까지 기다립니다. act 안에서 조금씩 쉬어야 그사이 화면이 다시 그려집니다. */
async function until(check: () => void) {
  const deadline = Date.now() + 4000;
  for (;;) {
    try {
      return check();
    } catch (e) {
      if (Date.now() > deadline) throw e;
    }
    await act(() => new Promise((r) => setTimeout(r, 20)));
  }
}

const waitText = (part: string) => until(() => expect(text()).toContain(part));

async function press(label: string, scope = "") {
  const find = () =>
    [...document.querySelectorAll<HTMLButtonElement>(`${scope} button`)].find(
      (b) => b.textContent?.trim() === label && !b.disabled,
    );
  await until(() => expect(find(), `버튼: ${label}`).toBeTruthy());
  await act(async () => find()!.click());
}

async function fill(selector: string, value: string) {
  const input = document.querySelector<HTMLInputElement>(selector)!;
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  await act(async () => {
    setter.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

const tick = (selector: string) =>
  act(async () => document.querySelector<HTMLInputElement>(selector)!.click());

it.skipIf(!API)("가입하고, 다른 기기에서 복구 코드로 이어 보고, 탈퇴한다", async () => {
  // 첫 기기: 가입 전에 띄운 별이 그대로 이어집니다.
  const phone = await openMe();
  const stamp = Math.random().toString(36).slice(2, 8);
  const starId = (await phone.api.createStar(`폰에서 띄운 별 ${stamp}`)).id;
  await phone.show();
  await waitText(`폰에서 띄운 별 ${stamp}`);
  expect(text()).toContain("다른 기기에서도 내 별 이어 보기");
  await press("가입하기");
  await press("패스키로 가입 (지문·얼굴)");
  await waitText("패스키와 복구 코드를 모두 잃으면 계정을 되찾을 수 없어요");
  const code = document.querySelector(".recovery-code")!.textContent!;
  // 저장했다고 하기 전에는 닫을 수 없습니다.
  await act(async () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
  expect(text()).toContain(code);
  await tick(".account-dialog input[type=checkbox]");
  await press("마치기");
  await waitText("내 계정");
  await waitText(`폰에서 띄운 별 ${stamp}`);
  expect(text()).not.toContain(code);
  expect(Object.keys({ ...localStorage })).toEqual(["salstar.session"]);
  const phoneSession = { ...localStorage };

  // 둘째 기기: 복구 코드로 로그인하고, 이 기기에서 띄운 별도 잇습니다.
  const laptop = await openMe();
  await laptop.api.createStar(`노트북에서 띄운 별 ${stamp}`);
  await laptop.show();
  await press("로그인");
  await waitText("이 기기에서 띄운 별도 내 계정에 이을게요");
  await fill("#login-code", "AAAAA");
  await press("코드로 로그인");
  await waitText("복구 코드가 맞지 않아요");
  await fill("#login-code", code.toLowerCase());
  await press("코드로 로그인");
  await waitText("로그인한 기기 2대");
  await waitText(`폰에서 띄운 별 ${stamp}`);
  expect(text()).toContain(`노트북에서 띄운 별 ${stamp}`);

  // 셋째 기기: 동기화된 패스키로 로그인했다가 로그아웃하면 내 별이 화면에서 사라집니다.
  const tablet = await openMe();
  await tablet.show();
  await press("로그인");
  await press("패스키로 로그인");
  await waitText(`폰에서 띄운 별 ${stamp}`);
  await press("로그아웃");
  await waitText("아직 띄운 별이 없어요");
  expect(text()).not.toContain(stamp);
  expect({ ...localStorage }).toEqual({});

  // 첫 기기에서 탈퇴: 별도 함께 사라집니다.
  const again = await openMe(phoneSession);
  await again.show();
  await waitText("내 계정");
  await press("새 복구 코드 받기");
  await waitText("새 복구 코드를 저장해 주세요");
  expect(document.querySelector(".recovery-code")!.textContent).not.toBe(code);
  await tick(".account-dialog input[type=checkbox]");
  await press("마치기");
  await press("탈퇴하기", ".me-card");
  await waitText("내 별과 이야기도 지우기");
  await press("탈퇴하기", ".account-dialog");
  await waitText("탈퇴했어요");
  await expect(again.api.getStar(starId)).rejects.toMatchObject({ status: 404 });
}, 30_000);
