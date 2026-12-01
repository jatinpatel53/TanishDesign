import JnmStockList from "@/components/jnm/JnmStockList";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { JnmItem, JnmStatus } from "@/lib/jnm";

export const dynamic = "force-dynamic";
export const metadata = { title: "JNM stock" };

export default async function JnmStockPage() {
  const status = await serverGet<JnmStatus>("/jnm-stock/status");
  const items = status?.available ? await serverGet<JnmItem[]>("/jnm-stock") : null;
  return (
    <>
      <PageHeader
        title="JNM stock"
        description="Products JNM has in stock for partner companies, with quantities on hand and partner prices before tax. Bills of materials can be priced from these."
      />
      {status?.available ? (
        <JnmStockList items={items ?? []} isSource={status.is_source} />
      ) : (
        <div className="card card-body max-w-xl text-sm text-slate-600">
          <p className="font-semibold text-slate-900">JNM stock is not available to your company</p>
          <p className="mt-1">JNM decides which companies can see its stock. Contact JNM if you would like access.</p>
        </div>
      )}
    </>
  );
}
