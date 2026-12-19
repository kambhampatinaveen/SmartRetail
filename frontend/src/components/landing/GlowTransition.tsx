/** Horizon cobalt glow transition between Hero and Stats sections. */
export function GlowTransition() {
  return (
    <div
      aria-hidden="true"
      className="relative h-28 sm:h-36 w-full overflow-hidden bg-white"
    >
      <div
        className="absolute inset-x-[-10%] bottom-[-65%] h-[140%] rounded-[50%]"
        style={{
          background:
            "radial-gradient(ellipse at center, rgba(47,99,255,0.22) 0%, rgba(238,242,255,0.65) 45%, rgba(255,255,255,0) 75%)",
        }}
      />
      <div className="absolute inset-x-0 bottom-0 h-px bg-[#d9dbe0]" />
    </div>
  );
}
