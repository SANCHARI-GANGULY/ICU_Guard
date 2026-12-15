import {useMemo} from 'react';
import {LandingPageFrame,type LandingPageProps} from './LandingPageFrame';
import {splitTypographyProps,usePageTypography,type PageTypographyProps} from './pageTypography';
import {SYLVA_TYPOGRAPHY} from './pageRecipes';
const SYLVA_HERO_VARIANTS=['living-green'] as const;
type SylvaHeroProps=LandingPageProps & PageTypographyProps & {variant?:'living-green'};
const SYLVA_HERO_BASE_URL='/landing-pages/inner-green-3d.html';
const SYLVA_HERO_TITLES={'living-green':'Sylva — Into the living world'};
function buildSylvaHeroDocument(_variant:never):string {throw Error('Only the requested Living Green variant is registered in this application');}

export function SylvaHero({ variant = "living-green", ...props }: SylvaHeroProps) {
  const safeVariant = SYLVA_HERO_VARIANTS.includes(variant) ? variant : "living-green";
  const [type, frame] = splitTypographyProps(props);
  const customization = usePageTypography(SYLVA_TYPOGRAPHY, type);
  const srcDoc = useMemo(
    () => (safeVariant === "living-green" ? undefined : buildSylvaHeroDocument(safeVariant)),
    [safeVariant],
  );

  return (
    <LandingPageFrame
      {...frame}
      key={safeVariant}
      customization={customization}
      title={SYLVA_HERO_TITLES[safeVariant]}
      sourceUrl={SYLVA_HERO_BASE_URL}
      srcDoc={srcDoc}
    />
  );
}
