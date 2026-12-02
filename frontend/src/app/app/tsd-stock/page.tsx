import TsdStockList from "@/components/tsd/TsdStockList";
import PageHeader from "@/components/ui/PageHeader";
import { serverGet } from "@/lib/api";
import type { TsdItem, TsdStatus } from "@/lib/tsd";

export const dynamic = "force-dynamic";
export const metadata = { title: "TSD stock" };

export default async function TsdStockPage() {
  const status = await serverGet<TsdStatus>("/tsd-stock/status");
  const items = status?.available ? await serverGet<TsdItem[]>("/tsd-stock") : null;
  return (
    <>
      <PageHeader
        title="TSD stock"
        description="Products TSD has in stock for partner companies, with quantities on hand and partner prices before tax. Bills of materials can be priced from these."
      />
      {status?.available ? (
        <TsdStockList items={items ?? []} isSource={status.is_source} />
      ) : (
        <div className="card card-body max-w-xl text-sm text-slate-600">
          <p className="font-semibold text-slate-900">TSD stock is not available to your company</p>
          <p className="mt-1">TSD decides which companies can see its stock. Contact TSD if you would like access.</p>
        </div>
      )}
    </>
  );
}
