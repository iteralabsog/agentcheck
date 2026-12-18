interface ConnectionStatusProps {
  backend: string;
  stream: string;
}

export function ConnectionStatus({ backend, stream }: ConnectionStatusProps) {
  return (
    <p className="text-sm text-slate-700">
      Backend: <span className="font-medium">{backend}</span>
      <span className="px-2 text-slate-400">·</span>
      Ereignisse: <span className="font-medium">{stream}</span>
    </p>
  );
}
