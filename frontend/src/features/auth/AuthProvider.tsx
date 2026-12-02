import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type { Session } from "@supabase/supabase-js";
import { configureApi } from "@/services/api/client";
import { getSupabaseClient, isAuthConfigured } from "./supabase";

type AuthStatus = "loading" | "signedIn" | "signedOut";

import type { SignUpResult } from "@/types/auth";

interface AuthValue {
  status: AuthStatus;
  session: Session | null;
  email: string | null;
  configured: boolean;
  signIn(email: string, password: string): Promise<void>;
  signUp(
    email: string,
    password: string,
    fullName?: string,
  ): Promise<SignUpResult>;
  signOut(): Promise<void>;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [session, setSession] = useState<Session | null>(null);
  const configured = isAuthConfigured();
  const refreshInFlight = useRef<Promise<boolean> | null>(null);

  const refreshAccessToken = useCallback(async (): Promise<boolean> => {
    if (!configured) return false;
    if (!refreshInFlight.current) {
      refreshInFlight.current = (async () => {
        const { data, error } = await getSupabaseClient().auth.refreshSession();
        if (error || !data.session) {
          setSession(null);
          setStatus("signedOut");
          return false;
        }
        setSession(data.session);
        return true;
      })().finally(() => {
        refreshInFlight.current = null;
      });
    }
    return refreshInFlight.current;
  }, [configured]);

  useEffect(() => {
    if (!configured) {
      setStatus("signedOut");
      return;
    }
    const supabase = getSupabaseClient();
    let active = true;
    void supabase.auth.getSession().then(({ data }) => {
      if (!active) return;
      setSession(data.session);
      setStatus(data.session ? "signedIn" : "signedOut");
    });
    const { data: listener } = supabase.auth.onAuthStateChange(
      (_event, next) => {
        if (!active) return;
        setSession(next);
        setStatus(next ? "signedIn" : "signedOut");
      },
    );
    return () => {
      active = false;
      listener.subscription.unsubscribe();
    };
  }, [configured]);

  useEffect(() => {
    configureApi({
      getAccessToken: async () => {
        if (!configured) return null;
        const { data } = await getSupabaseClient().auth.getSession();
        return data.session?.access_token ?? null;
      },
      refreshToken: refreshAccessToken,
      onUnauthorized: () => {
        setSession(null);
        setStatus("signedOut");
        if (configured) void getSupabaseClient().auth.signOut();
      },
    });
  }, [configured, refreshAccessToken]);

  const signIn = useCallback(
    async (email: string, password: string) => {
      if (!configured) throw new Error("Authentication is not configured.");
      const { data, error } = await getSupabaseClient().auth.signInWithPassword(
        { email, password },
      );
      if (error) throw error;
      setSession(data.session);
      setStatus("signedIn");
    },
    [configured],
  );

  const signUp = useCallback(
    async (
      email: string,
      password: string,
      fullName?: string,
    ): Promise<SignUpResult> => {
      if (!configured) throw new Error("Authentication is not configured.");
      const { data, error } = await getSupabaseClient().auth.signUp({
        email,
        password,
        options: fullName ? { data: { full_name: fullName } } : undefined,
      });
      if (error) throw error;
      if (data.session) {
        setSession(data.session);
        setStatus("signedIn");
        return { needsConfirmation: false, email };
      }
      return { needsConfirmation: true, email };
    },
    [configured],
  );

  const signOut = useCallback(async () => {
    if (configured) await getSupabaseClient().auth.signOut();
    setSession(null);
    setStatus("signedOut");
  }, [configured]);

  const value = useMemo<AuthValue>(
    () => ({
      status,
      session,
      email: session?.user.email ?? null,
      configured,
      signIn,
      signUp,
      signOut,
    }),
    [status, session, configured, signIn, signUp, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}
