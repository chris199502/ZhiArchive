import type { ExpressiveCodeConfig, LicenseConfig, NavBarConfig, ProfileConfig, SiteConfig } from "./types/config";
import { LinkPreset } from "./types/config";
export const siteConfig: SiteConfig = {
    title: "藏巧守拙文集", subtitle: "文章 · 回答 · 想法", lang: "zh_CN",
    themeColor: { hue: 165, fixed: false },
    banner: { enable: false, src: "", credit: { enable: false, text: "", url: "" } },
    toc: { enable: true, depth: 2 }, favicon: [{ src: "/icon.svg" }],
};
export const navBarConfig: NavBarConfig = {
    links: [LinkPreset.Home, LinkPreset.Archive,
        { name: "文章", url: "/archive/?category=文章" },
        { name: "回答", url: "/archive/?category=回答" },
        { name: "想法", url: "/archive/?category=想法" },
    ],
};
export const profileConfig: ProfileConfig = {
    avatar: "/icon.svg", name: "藏巧守拙", bio: "交易、生活与思考。按时间收藏，慢慢读。", links: [],
};
export const licenseConfig: LicenseConfig = { enable: false, name: "", url: "" };
export const expressiveCodeConfig: ExpressiveCodeConfig = { theme: "github-dark" };
