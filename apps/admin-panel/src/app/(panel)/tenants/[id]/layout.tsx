import { TenantFrame } from "@/components/tenants/tenant-frame";

export default async function TenantLayout({ params, children }: LayoutProps<"/tenants/[id]">) {
  const { id } = await params;
  return <TenantFrame id={id}>{children}</TenantFrame>;
}
