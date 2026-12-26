// Which of the two websites this build is (D-187): the customers' site and app, or the company's own area. Set at build time
// (vite.config.ts, vite.team.config.ts), so the code for one is left out of the files of the other.
declare const __TEAM_SITE__: boolean | undefined;

export const TEAM_SITE: boolean = typeof __TEAM_SITE__ !== "undefined" && __TEAM_SITE__;
