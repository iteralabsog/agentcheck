interface MockBannerProps {
  mock: boolean | null;
  intelligenceMode: string | null;
}

export function MockBanner({ mock, intelligenceMode }: MockBannerProps) {
  if (mock === null) {
    return (
      <p className="rounded border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700">
        Modus wird geladen.
      </p>
    );
  }
  if (mock) {
    return (
      <p className="rounded border border-amber-400 bg-amber-50 px-3 py-2 text-sm font-medium text-amber-950">
        MOCK · simulierte Kampagne · INTELLIGENCE_MODE={intelligenceMode}
      </p>
    );
  }
  return (
    <p className="rounded border border-slate-400 bg-slate-50 px-3 py-2 text-sm text-slate-800">
      Echtbetrieb · INTELLIGENCE_MODE={intelligenceMode}
    </p>
  );
}
