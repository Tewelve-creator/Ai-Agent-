import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import "./landing.css";

/** 品牌标：青绿渐变方标 + 办公楼与智能节点 */
function OfficeBrandIcon({ gradId = "lpBrandGrad" }: { gradId?: string }) {
  return (
    <svg viewBox="0 0 32 32" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id={gradId} x1="6" y1="4" x2="28" y2="30" gradientUnits="userSpaceOnUse">
          <stop stopColor="#5EEAD4" />
          <stop offset="0.55" stopColor="#2DD4BF" />
          <stop offset="1" stopColor="#0EA5E9" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="28" height="28" rx="8" fill={`url(#${gradId})`} />
      <path
        d="M10 23V11.5c0-.8.65-1.45 1.45-1.45h9.1c.8 0 1.45.65 1.45 1.45V23"
        stroke="#041016"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
        opacity="0.88"
      />
      <path d="M10 23h12" stroke="#041016" strokeWidth="1.7" strokeLinecap="round" opacity="0.88" />
      <path d="M16 10.05V23" stroke="#041016" strokeWidth="1.5" strokeLinecap="round" opacity="0.55" />
      <rect x="12.2" y="13.2" width="2.2" height="2.2" rx="0.45" fill="#041016" opacity="0.75" />
      <rect x="17.6" y="13.2" width="2.2" height="2.2" rx="0.45" fill="#041016" opacity="0.75" />
      <rect x="12.2" y="17.4" width="2.2" height="2.2" rx="0.45" fill="#041016" opacity="0.75" />
      <rect x="17.6" y="17.4" width="2.2" height="2.2" rx="0.45" fill="#041016" opacity="0.55" />
      <circle cx="23.2" cy="9.2" r="2.35" fill="#F0FDFA" />
      <path
        d="M22.35 9.2h1.7M23.2 8.35v1.7"
        stroke="#0F766E"
        strokeWidth="1.2"
        strokeLinecap="round"
      />
    </svg>
  );
}

export default function LandingPage() {
  const [navOpen, setNavOpen] = useState(false);

  useEffect(() => {
    document.body.classList.add("landing-body");
    return () => document.body.classList.remove("landing-body");
  }, []);

  return (
    <div className="landing-root">
      <header className="lp-site-header">
        <div className="lp-header-inner">
          <a className="lp-brand" href="#top" aria-label="智能办公系统">
            <div className="lp-brand-mark" aria-hidden="true">
              <OfficeBrandIcon gradId="lpBrandGradHeader" />
            </div>
            <div className="lp-brand-text">
              <div className="lp-brand-name">智能办公系统</div>
              <div className="lp-brand-tag">AI 驱动的自动化办公</div>
            </div>
          </a>

          <nav className={`lp-nav${navOpen ? " is-open" : ""}`} id="site-nav" aria-label="主导航">
            <a href="#top" className="is-active" onClick={() => setNavOpen(false)}>
              首页
            </a>
            <a href="#features" onClick={() => setNavOpen(false)}>
              能力
            </a>
            <a href="#security" onClick={() => setNavOpen(false)}>
              安全
            </a>
            <a href="#contact" onClick={() => setNavOpen(false)}>
              联系
            </a>
            <Link className="lp-nav-cta" to="/login" onClick={() => setNavOpen(false)}>
              立即体验
            </Link>
          </nav>

          <button
            className="lp-menu-toggle"
            type="button"
            aria-expanded={navOpen}
            aria-controls="site-nav"
            aria-label={navOpen ? "关闭菜单" : "打开菜单"}
            onClick={() => setNavOpen((v) => !v)}
          >
            菜单
          </button>
        </div>
      </header>

      <main className="lp-page" id="top">
        <section className="lp-hero" aria-labelledby="hero-title">
          <div className="lp-left-column">
            <h1 className="lp-title" id="hero-title">
              和智能办公一起
              <br />
              完成更多工作
            </h1>
            <p className="lp-description">
              连接公司工具，保障数据安全，提升团队每一个项目的推进效率。熟悉的智能助手能力，专为办公场景重新设计。
            </p>
            <div className="lp-actions" id="cta">
              <Link className="lp-btn lp-btn-primary" to="/login">
                立即体验
              </Link>
              <a className="lp-btn lp-btn-secondary" href="#contact">
                联系销售
              </a>
            </div>
          </div>

          <div className="lp-visual">
            <img
              src="/images/hero-agent-office.png"
              width={1024}
              height={768}
              alt="智能办公系统：智能协作核心可视化"
              fetchPriority="high"
            />
          </div>
        </section>

        <section className="lp-features" id="features" aria-label="核心能力">
          <article className="lp-feature">
            <div className="lp-feature-label">连接</div>
            <h3>接入现有工具</h3>
            <p>
              对接文档、日历、沟通与知识库，智能助手在你已有的工作流里直接动手，而不是另起一套系统。
            </p>
          </article>
          <article className="lp-feature" id="security">
            <div className="lp-feature-label">安全</div>
            <h3>企业级数据边界</h3>
            <p>
              权限隔离、审计留痕与私有上下文，默认保护组织数据，让智能助手只在授权范围内行动。
            </p>
          </article>
          <article className="lp-feature">
            <div className="lp-feature-label">协同</div>
            <h3>人机一起推进项目</h3>
            <p>从纪要整理、方案起草到任务跟进，多人与多助手协同，把重复劳动交给自动化。</p>
          </article>
        </section>
      </main>

      <footer className="lp-site-footer" id="contact">
        <div className="lp-footer-inner">
          <div className="lp-footer-brand">
            <div className="lp-footer-brand-row">
              <div className="lp-brand-mark" aria-hidden="true">
                <OfficeBrandIcon gradId="lpBrandGradFooter" />
              </div>
              <div className="lp-brand-text">
                <div className="lp-brand-name">智能办公系统</div>
                <div className="lp-brand-tag">AI 驱动的自动化办公</div>
              </div>
            </div>
            <p className="lp-footer-copy">© 2026 智能办公系统 · 保留所有权利</p>
          </div>

          <div className="lp-footer-cols">
            <div className="lp-footer-col">
              <h5>产品</h5>
              <ul>
                <li>
                  <a href="#features">核心能力</a>
                </li>
                <li>
                  <a href="#security">安全合规</a>
                </li>
                <li>
                  <Link to="/login">立即体验</Link>
                </li>
              </ul>
            </div>
            <div className="lp-footer-col">
              <h5>商务</h5>
              <ul>
                <li>
                  <a href="mailto:sales@agent-office.local">联系销售</a>
                </li>
                <li>
                  <span>企业方案咨询</span>
                </li>
                <li>
                  <span>私有化部署</span>
                </li>
              </ul>
            </div>
            <div className="lp-footer-col">
              <h5>资源</h5>
              <ul>
                <li>
                  <span>使用指南</span>
                </li>
                <li>
                  <span>API 文档</span>
                </li>
                <li>
                  <span>更新日志</span>
                </li>
              </ul>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}
