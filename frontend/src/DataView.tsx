export function DataView({value}: {value: unknown}) {
  return <pre className="v2-data">{JSON.stringify(value, null, 2)}</pre>;
}
