import { VigilCommandCenter } from "@/components/VigilCommandCenter";
import { loadVigilData } from "@/lib/vigilData";

export const dynamic = "force-dynamic";

export default async function Page() {
  const data = await loadVigilData();
  return <VigilCommandCenter initialData={data} />;
}
