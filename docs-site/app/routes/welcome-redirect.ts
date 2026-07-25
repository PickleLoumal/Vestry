import { useEffect } from "react";
import { useNavigate } from "react-router";

export default function WelcomeRedirect() {
  const navigate = useNavigate();

  useEffect(() => {
    navigate("/docs", { replace: true });
  }, [navigate]);

  return null;
}
