import source from '../../../../branding/logo-on-light.svg?raw';

/** The mark with its lettering in the colour of the text around it, so that one file fits every theme. */
const svg = source.replace('stroke="#12142B"', 'stroke="currentColor"').replace('<svg ', '<svg height="100%" aria-hidden="true" ');
export const Logo = ({ height = 28 }: { height?: number }) => <span style={{ display: 'inline-flex', height }} dangerouslySetInnerHTML={{ __html: svg }} />;
