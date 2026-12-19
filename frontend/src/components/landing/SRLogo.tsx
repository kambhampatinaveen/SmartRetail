interface SRLogoProps {
  className?: string;
}

/** Simple geometric "SR" wordmark SVG in the KV monochrome + cobalt style. */
export function SRLogo({ className = "h-8 w-auto" }: SRLogoProps) {
  return (
    <svg
      viewBox="0 0 88 36"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-label="Sai SmartRetail"
    >
      <rect x="0" y="2" width="32" height="32" fill="#111111" />
      <rect x="24" y="2" width="8" height="8" fill="#2f63ff" />
      <path
        d="M9 22.5C9 24.4 10.7 25.5 13 25.5C15.2 25.5 16.8 24.5 16.8 22.9C16.8 21.4 15.6 20.6 13.1 20.1L11.9 19.9C8.9 19.3 7.2 17.8 7.2 15.3C7.2 12.6 9.6 10.8 12.9 10.8C16.1 10.8 18.5 12.4 18.7 15.2H16C15.8 13.8 14.6 13 12.9 13C11.1 13 9.9 13.8 9.9 15.2C9.9 16.5 11 17.2 13.2 17.6L14.4 17.8C17.6 18.4 19.5 19.9 19.5 22.7C19.5 25.7 16.9 27.7 13 27.7C9 27.7 6.3 25.7 6.2 22.5H9Z"
        fill="#FFFFFF"
      />
      <text
        x="42"
        y="26"
        fontFamily="Anton, Impact, sans-serif"
        fontSize="24"
        fill="#111111"
        letterSpacing="1"
      >
        SR
      </text>
      <rect x="74" y="20" width="6" height="6" fill="#2f63ff" />
    </svg>
  );
}
