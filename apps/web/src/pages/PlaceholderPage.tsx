type PlaceholderPageProps = {
  title: string;
  description: string;
  phaseTag: string;
  routePath: string;
  futurePhases: string[];
};

export function PlaceholderPage({
  title,
  description,
  phaseTag,
  routePath,
  futurePhases,
}: PlaceholderPageProps) {
  return (
    <section className="page">
      <div className="page__lead">
        <div>
          <p className="page__eyebrow">{phaseTag}</p>
          <h2 className="page__title">{title}</h2>
        </div>
        <code className="page__route">{routePath}</code>
      </div>

      <p className="page__description">{description}</p>

      <div className="page__band">
        <div>
          <p className="page__band-label">当前状态</p>
          <p className="page__band-value">
            此模块为占位页面。
          </p>
        </div>
        <div>
          <p className="page__band-label">后续功能</p>
          <ul className="page__future-list">
            {futurePhases.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
