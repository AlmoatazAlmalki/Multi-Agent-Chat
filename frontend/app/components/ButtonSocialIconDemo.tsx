"use client";

import { Button } from "@/components/ui/button";
import { API_BASE } from "../lib/config";

const ButtonSocialIconDemo = () => {
  return (
    <div className="flex items-center justify-center gap-4 flex-wrap">
      {/* google */}
      <Button
        variant="outline"
        type="button"
        onClick={() => { window.location.href = `${API_BASE}/auth/google/login`; }}
        className="rounded-lg hover:scale-120 transition-all duration-300 cursor-pointer"
      >
        <img
          src="https://images.shadcnspace.com/assets/svgs/icon-google.svg"
          alt="google icon"
          className="h-4 w-4"
        />
      </Button>
      {/* github */}
      <Button
        variant="outline"
        type="button"
        onClick={() => { window.location.href = `${API_BASE}/auth/github/login`; }}
        className="rounded-lg hover:scale-120 transition-all duration-300 cursor-pointer"
      >
        <img
          src="https://images.shadcnspace.com/assets/svgs/icon-github.svg"
          alt="github icon"
          className="dark:hidden h-4 w-4"
        />
        <img
          src="https://images.shadcnspace.com/assets/svgs/icon-github-white.svg"
          alt="github icon"
          className="hidden dark:block h-4 w-4"
        />
      </Button>
    </div>
  );
};

export default ButtonSocialIconDemo;
