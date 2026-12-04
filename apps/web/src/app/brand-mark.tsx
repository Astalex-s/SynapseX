import Image from "next/image";

export function BrandMark({ size }: { size: number }) {
  // The adjacent heading or wordmark supplies the accessible name.
  const src = size > 160 ? "/synapsex-mark-large.webp" : "/synapsex-mark.webp";
  return <Image src={src} alt="" width={size} height={size} unoptimized />;
}
