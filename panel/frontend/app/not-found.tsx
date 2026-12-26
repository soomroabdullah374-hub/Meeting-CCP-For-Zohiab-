import Link from "next/link";
import { Mark } from "@/components/Capsules";

export default function NotFound() {
  return (
    <main className="mx-auto max-w-xl px-6 py-20">
      <Mark size={40} />
      <h1 className="mt-8">There is no page here</h1>
      <p className="my-4 text-lg">The address may be mistyped.</p>
      <Link href="/" className="button button-main">
        My meetings
      </Link>
    </main>
  );
}
