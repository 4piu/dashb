import { useEffect, useState } from 'react';
import './index.css';

type ThemeInfo = {
  id: string;
  name: string;
  path: string;
  description?: string;
  version?: string;
  preview?: string;
  /** Why the theme can't be opened. */
  problem?: string;
};

function App() {
  const [themes, setThemes] = useState<ThemeInfo[]>([]);
  const [status, setStatus] = useState('loading themes...');

  useEffect(() => {
    let cancelled = false;

    fetch('/api/themes')
      .then((response) => {
        if (!response.ok) {
          throw new Error(`HTTP ${response.status}`);
        }
        return response.json() as Promise<{ themes: ThemeInfo[] }>;
      })
      .then(({ themes: nextThemes }) => {
        if (cancelled) {
          return;
        }
        setThemes(nextThemes);
        setStatus(nextThemes.length ? 'choose a dashboard theme' : 'no themes found');
      })
      .catch(() => {
        if (cancelled) {
          return;
        }
        setStatus('could not load the themes. Is Dashb running?');
      });

    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <main className="theme-selector">
      <section className="theme-card" aria-labelledby="theme-selector-title">
        <header className="theme-header">
          <span className="brand">dashb</span>
          <h1 id="theme-selector-title">Theme Selector</h1>
        </header>
        <p className="status">{status}</p>

        <div className="theme-list">
          {themes.map((theme) => {
            const content = (
              <>
                {theme.preview && <img src={theme.preview} alt="" loading="lazy" />}
                <span>
                  <strong>{theme.name}</strong>
                  {theme.description && <small>{theme.description}</small>}
                  {theme.problem && <small className="theme-warning">{theme.problem}</small>}
                </span>
                {theme.version && <em>v{theme.version}</em>}
              </>
            );
            return theme.problem ? (
              <div key={theme.id} className="theme-link theme-broken">
                {content}
              </div>
            ) : (
              <a key={theme.id} className="theme-link" href={theme.path}>
                {content}
              </a>
            );
          })}
        </div>
      </section>
    </main>
  );
}

export default App;
