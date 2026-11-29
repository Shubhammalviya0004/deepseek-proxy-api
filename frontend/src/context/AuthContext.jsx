import { createContext, useCallback, useContext, useState } from "react";
import { apiRequest } from "../services/api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  // Keys and chat history stay in memory, including across client-side navigation.
  const [session, setSession] = useState(null);
  const [messages, setMessages] = useState([]);
  const [notice, setNotice] = useState("");
  const invalidate = useCallback(() => {
    setSession(null);
    setMessages([]);
    setNotice("Your key has expired or was revoked. Log in again to continue.");
  }, []);
  const login = async (email, password) => {
    const response = await apiRequest("/api/v1/auth/login", {
      method: "POST",
      body: { email, password },
    });
    const data = await response.json();
    setSession(data);
    setMessages([]);
    setNotice("");
  };
  const request = useCallback(
    (path, options = {}) =>
      apiRequest(path, {
        ...options,
        key: session?.auth_key,
        onAuthFailure: invalidate,
      }),
    [session?.auth_key, invalidate],
  );
  const regenerate = async () => {
    const response = await request("/api/v1/auth/regenerate-key", {
      method: "POST",
    });
    const data = await response.json();
    setSession(data);
    return data;
  };
  const logout = async () => {
    await request("/api/v1/auth/logout", { method: "POST" });
    setSession(null);
    setMessages([]);
    setNotice("");
  };
  return (
    <AuthContext.Provider
      value={{
        session,
        login,
        logout,
        request,
        regenerate,
        invalidate,
        messages,
        setMessages,
        notice,
        setNotice,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);
