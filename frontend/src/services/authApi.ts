import { apiClient, type AuthTokens } from "../utils/apiClient";
import type { User } from "../types/user";

interface Challenge { url: string; state: string; binding: string }
export interface GmailConnection { connected: boolean; revoked?: boolean }

async function authorize<T>(path: string, authenticated: boolean): Promise<T> {
  const popup = window.open("about:blank", "_blank", "popup,width=550,height=720");
  if (!popup) throw new Error("Popup blocked");
  popup.opener = null;
  let channel: BroadcastChannel | undefined;
  let timeout: number | undefined;
  let check: number | undefined;
  try {
    const {url, state, binding} = await apiClient.post<Challenge>(path + "/start", {}, {authenticated});
    if (new URL(url).origin !== "https://accounts.google.com") throw new Error("Invalid authorization origin");
    channel = new BroadcastChannel("google-" + state);
    const receiver = channel;
    const code = await new Promise<string>((resolve, reject) => {
      receiver.onmessage = ({data}) => {
        if (data?.state === state) data.code ? resolve(data.code) : reject(new Error("Declined"));
      };
      timeout = window.setTimeout(() => reject(new Error("Expired")), 300000);
      check = window.setInterval(() => {
        if (popup.closed) reject(new Error("Closed"));
      }, 1000);
      popup.location.replace(url);
    });
    return await apiClient.post<T>(authenticated ? path + "/authorize" : path,
      {code, state, binding}, {authenticated, retryOnUnauthorized: false});
  } finally {
    window.clearTimeout(timeout);
    window.clearInterval(check);
    channel?.close();
    popup.close();
  }
}

export const authApi = {
  login: () => authorize<AuthTokens>("/auth/google", false),
  gmail: () => authorize<GmailConnection>("/integrations/gmail", true),
  connection: () => apiClient.get<GmailConnection>("/integrations/gmail"),
  disconnect: () => apiClient.post<GmailConnection>("/integrations/gmail/disconnect"),
  me: () => apiClient.get<User>("/auth/me"),
  logout: (refreshToken: string) =>
    apiClient.post<{ success: boolean }>(
      "/auth/logout",
      { refresh_token: refreshToken },
      { authenticated: false, retryOnUnauthorized: false },
    ),
};
