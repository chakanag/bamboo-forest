/**
 * 패스키(WebAuthn): 서버가 준 JSON 설정과 브라우저 API 사이의 변환
 *
 * 서버와는 base64url 글자로 주고받고, 브라우저에는 바이트로 넘깁니다. 비밀 키는 기기나 암호
 * 관리자 밖으로 나오지 않고, 지문·얼굴 정보도 사이트로 오지 않습니다.
 */

import type { PasskeyOptionsJson } from "./types";

export class PasskeyError extends Error {
  constructor(
    message: string,
    /** 사용자가 창을 닫았거나 시간이 지남 */
    readonly cancelled = false,
  ) {
    super(message);
    this.name = "PasskeyError";
  }
}

export function fromBase64Url(text: string): Uint8Array<ArrayBuffer> {
  const binary = atob(text.replace(/-/g, "+").replace(/_/g, "/"));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

export function toBase64Url(buffer: ArrayBuffer): string {
  let binary = "";
  for (const byte of new Uint8Array(buffer)) binary += String.fromCharCode(byte);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** 이 브라우저에서 패스키를 쓸 수 있는지. 앱 안의 브라우저 등은 못 쓰는 경우가 많습니다. */
export async function passkeySupported(): Promise<boolean> {
  if (typeof window === "undefined" || !window.PublicKeyCredential || !navigator.credentials) return false;
  try {
    return await window.PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable();
  } catch {
    return false;
  }
}

function descriptors(list: unknown): PublicKeyCredentialDescriptor[] {
  if (!Array.isArray(list)) return [];
  return list.map((c) => ({ ...c, type: "public-key", id: fromBase64Url(c.id) }));
}

function wrap(e: unknown): PasskeyError {
  // DOMException은 환경에 따라 Error의 인스턴스가 아닐 수 있어서 이름만 봅니다.
  const name = (e as { name?: string } | null)?.name ?? "";
  if (name === "NotAllowedError" || name === "AbortError") {
    return new PasskeyError("패스키 창이 닫혔어요. 다시 해 보거나 복구 코드를 써 주세요.", true);
  }
  if (name === "InvalidStateError") return new PasskeyError("이 기기에는 이미 패스키가 있어요.");
  return new PasskeyError("이 브라우저에서는 패스키를 쓸 수 없어요. 복구 코드를 써 주세요.");
}

/** 새 패스키를 만들고 서버에 보낼 응답을 돌려줍니다. */
export async function createPasskey(json: PasskeyOptionsJson): Promise<Record<string, unknown>> {
  const user = json.user as { id: string; name: string; displayName: string };
  const publicKey = {
    ...json,
    challenge: fromBase64Url(json.challenge),
    user: { ...user, id: fromBase64Url(user.id) },
    excludeCredentials: descriptors(json.excludeCredentials),
  } as unknown as PublicKeyCredentialCreationOptions;
  let credential: PublicKeyCredential | null;
  try {
    credential = (await navigator.credentials.create({ publicKey })) as PublicKeyCredential | null;
  } catch (e) {
    throw wrap(e);
  }
  if (!credential) throw new PasskeyError("패스키를 만들지 못했어요.");
  const response = credential.response as AuthenticatorAttestationResponse;
  return {
    id: credential.id,
    rawId: toBase64Url(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: toBase64Url(response.clientDataJSON),
      attestationObject: toBase64Url(response.attestationObject),
    },
    clientExtensionResults: {},
  };
}

/** 가지고 있는 패스키로 서명하고 서버에 보낼 응답을 돌려줍니다. */
export async function signWithPasskey(json: PasskeyOptionsJson): Promise<Record<string, unknown>> {
  const publicKey = {
    ...json,
    challenge: fromBase64Url(json.challenge),
    allowCredentials: descriptors(json.allowCredentials),
  } as unknown as PublicKeyCredentialRequestOptions;
  let credential: PublicKeyCredential | null;
  try {
    credential = (await navigator.credentials.get({ publicKey })) as PublicKeyCredential | null;
  } catch (e) {
    throw wrap(e);
  }
  if (!credential) throw new PasskeyError("패스키를 확인하지 못했어요.");
  const response = credential.response as AuthenticatorAssertionResponse;
  return {
    id: credential.id,
    rawId: toBase64Url(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: toBase64Url(response.clientDataJSON),
      authenticatorData: toBase64Url(response.authenticatorData),
      signature: toBase64Url(response.signature),
      userHandle: response.userHandle ? toBase64Url(response.userHandle) : null,
    },
    clientExtensionResults: {},
  };
}
