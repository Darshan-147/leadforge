import { redirect } from "next/navigation";
import Dashboard from "@/components/dashboard";
import { isSessionExpired } from "@/lib/auth-session";
import { createClient } from "@/lib/supabase/server";

export default async function DashboardPage() {
  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) redirect("/login");
  if (isSessionExpired(user.last_sign_in_at)) {
    redirect("/login?reason=session_expired");
  }
  return <Dashboard />;
}
