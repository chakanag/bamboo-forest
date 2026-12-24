/** 약관·방침에서 운영자가 아직 정하지 않은 값 표시 */
export default function Pending({ value, label }: { value: string | null; label: string }) {
  if (value) return <>{value}</>;
  return <mark title="운영자가 정해야 하는 값이에요">[정해 주세요: {label}]</mark>;
}
