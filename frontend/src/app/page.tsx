import { redirect } from "next/navigation";
import { isSessionExpired } from "@/lib/auth-session";
import { createClient } from "@/lib/supabase/server";

export default async function Home() {
  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  redirect(
    user && !isSessionExpired(user.last_sign_in_at) ? "/dashboard" : "/login",
  );
}
