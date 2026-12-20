/** 미리보기 이미지 글자 크기: 글이 길수록 줄여 한 화면에 들어가게 합니다. */
export function headlineSize(text: string): number {
  const n = Array.from(text).length;
  if (n <= 20) return 72;
  if (n <= 45) return 60;
  if (n <= 80) return 50;
  if (n <= 130) return 42;
  return 36;
}
