"use client";

import { useParams } from "next/navigation";
import { MeetingView } from "@/components/MeetingView";

export default function MeetingPage() {
  const { id } = useParams<{ id: string }>();
  return <MeetingView key={id} id={Number(id) || 0} />;
}
