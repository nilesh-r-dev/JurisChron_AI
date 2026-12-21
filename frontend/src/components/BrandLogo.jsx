import logo from "../assets/brand/jurischron-logo.svg";

export default function BrandLogo({ large = false }) {
  return (
    <img
      src={logo}
      alt="JurisChron"
      className={
        large ? "brand-logo brand-logo-large" : "brand-logo"
      }
    />
  );
}
