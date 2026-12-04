import Image from "next/image";

export function BrandMark({ size }: { size: number }) {
  // The adjacent heading or wordmark supplies the accessible name.
  return <Image src="/synapsex-mark.webp" alt="" width={size} height={size} unoptimized />;
}
