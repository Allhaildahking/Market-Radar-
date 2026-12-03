import DataSection from "./SectionClient";

export default async function Page({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params;
  return <DataSection section={section} />;
}
