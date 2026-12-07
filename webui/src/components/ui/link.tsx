import { linkHandler } from "../../lib/router";

export function Link({ to, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement> & { to: string }) {
  return <a href={to} onClick={linkHandler(to)} {...props} />;
}
