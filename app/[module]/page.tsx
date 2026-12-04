"use client";

import { useParams } from "next/navigation";
import DataSection from "./SectionClient";

export default function ModulePage() {
  const params = useParams<{ module: string }>();
  return <DataSection section={String(params?.module || "")} />;
}
