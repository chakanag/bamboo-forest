"use client";

import { useEffect } from "react";

import { watchPageZoom } from "@/lib/pageZoom";

/** 화면이 확대된 동안 우주 화면에서도 옮기고 되돌릴 수 있게 합니다. */
export default function PageZoom() {
  useEffect(() => watchPageZoom(), []);
  return null;
}
