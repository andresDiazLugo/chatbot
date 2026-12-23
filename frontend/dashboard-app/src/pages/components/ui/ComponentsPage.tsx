import { useToast, type ToastVariant } from '@/app/providers';
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
  Input,
  Label,
  LoaderGrid,
  Textarea,
} from '@shared/ui';

const variants = ['default', 'filled', 'ghost'] as const;
const sizes = ['sm', 'md', 'lg'] as const;

export function ComponentsPage() {
  const { toast } = useToast();

  const showToast = (variant: ToastVariant) => {
    toast({
      variant,
      title: `${variant[0].toUpperCase()}${variant.slice(1)} notification`,
      description: 'This toast demonstrates a reusable feedback state.',
    });
  };

  return (
    <main className="min-h-screen bg-neutral-light px-4 py-6 text-discord-black sm:px-6 sm:py-8 lg:px-10 lg:py-12">
      <div className="mx-auto max-w-large-desktop">
        <header className="mb-10">
          <p className="mb-3 font-sans text-heading-ui font-semibold uppercase tracking-[0.08em] text-neutral-dark">
            Shared UI
          </p>
          <h1 className="font-display-nord text-heading-2-lg font-bold tracking-tight sm:text-heading-1-lg">
            Components
          </h1>
          <p className="mt-3 max-w-2xl font-sans text-body text-neutral-dark">
            A living catalog of the reusable components available to the dashboard.
          </p>
        </header>

        <Card>
          <CardHeader>
            <CardTitle>Input</CardTitle>
            <CardDescription>
              Form input with labels, hints, accessible errors, variants, and sizes.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="grid gap-8 lg:grid-cols-3">
              {variants.map((variant) => (
                <Input
                  key={variant}
                  label={`${variant[0].toUpperCase()}${variant.slice(1)} input`}
                  placeholder="Enter a value"
                  variant={variant}
                  hint="Optional helper text"
                />
              ))}
            </div>

            <div className="mt-10 grid gap-8 border-t border-neutral-border pt-8 md:grid-cols-3">
              {sizes.map((inputSize) => (
                <Input
                  key={inputSize}
                  label={`${inputSize.toUpperCase()} size`}
                  placeholder="Input size"
                  inputSize={inputSize}
                />
              ))}
            </div>

            <div className="mt-10 grid gap-8 border-t border-neutral-border pt-8 md:grid-cols-2">
              <Input
                label="With hint"
                placeholder="name@example.com"
                type="email"
                hint="We'll never share your email."
              />
              <Input
                label="With error"
                placeholder="Required value"
                error="This field is required."
              />
            </div>
          </CardContent>
        </Card>

        <Card className="mt-8 max-w-xl">
          <CardHeader>
            <CardTitle>Workspace overview</CardTitle>
            <CardDescription>
              A standalone reusable Card with header, content, and footer.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="rounded-standard bg-neutral-light p-4 font-sans text-body text-neutral-charcoal">
              Your organization is ready to add products and invite team members.
            </div>
          </CardContent>
          <CardFooter className="justify-between">
            <span className="font-sans text-caption text-neutral-dark">Card preview</span>
            <Button size="sm" variant="outline">
              View details
            </Button>
          </CardFooter>
        </Card>

        <section className="mt-8">
          <div className="mb-5">
            <h2 className="font-body text-heading-2-md font-bold">Card variants</h2>
            <p className="mt-1 font-sans text-body text-neutral-dark">
              Choose a visual treatment with the{' '}
              <code className="rounded-subtle bg-neutral-light px-1.5 py-0.5 text-caption">
                variant
              </code>{' '}
              prop.
            </p>
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <Card variant="dark">
              <CardHeader>
                <CardTitle>Dark</CardTitle>
                <CardDescription className="text-neutral-medium">
                  For dark surfaces and focused contexts.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <p className="font-sans text-body text-neutral-white/80">
                  Dark surface with subtle elevation.
                </p>
              </CardContent>
            </Card>
            <Card variant="feature">
              <CardHeader>
                <CardTitle>Feature</CardTitle>
                <CardDescription className="text-neutral-medium">
                  For highlighted product capabilities.
                </CardDescription>
              </CardHeader>
              <CardContent>
                <p className="font-sans text-body text-neutral-white/80">
                  Feature surface with interactive hover feedback.
                </p>
              </CardContent>
            </Card>
            <Card variant="flat">
              <CardHeader>
                <CardTitle>Flat</CardTitle>
                <CardDescription>For layout grouping without a surface.</CardDescription>
              </CardHeader>
              <CardContent>
                <p className="font-sans text-body text-neutral-dark">
                  Transparent background and no shadow.
                </p>
              </CardContent>
            </Card>
            <Card variant="outline">
              <CardHeader>
                <CardTitle>Outline</CardTitle>
                <CardDescription>For emphasized boundaries and selection states.</CardDescription>
              </CardHeader>
              <CardContent>
                <p className="font-sans text-body text-neutral-dark">
                  Brand-colored border with a clean surface.
                </p>
              </CardContent>
            </Card>
          </div>
        </section>

        <Card className="mt-8">
          <CardHeader>
            <CardTitle>Button</CardTitle>
            <CardDescription>
              Action button variants and sizes for shared interactions.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap items-center gap-4">
            <Button>Primary</Button>
            <Button variant="secondary">Secondary</Button>
            <Button variant="outline">Outline</Button>
            <Button variant="ghost">Ghost</Button>
            <Button variant="danger" size="sm">
              Danger
            </Button>
            <Button variant="primary" size="sm" loading>
              Saving
            </Button>
            <Button size="icon" aria-label="Add">
              +
            </Button>
          </CardContent>
          <CardFooter>
            <p className="font-sans text-caption text-neutral-dark">
              All buttons include focus and disabled states.
            </p>
          </CardFooter>
        </Card>

        <Card className="mt-8">
          <CardHeader>
            <CardTitle>Label</CardTitle>
            <CardDescription>
              Reusable labels with semantic states and typography variants.
            </CardDescription>
          </CardHeader>
          <CardContent className="grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
            <div className="grid gap-2">
              <Label htmlFor="label-default">Default label</Label>
              <Input id="label-default" placeholder="Default" />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="label-muted" variant="muted">
                Muted label
              </Label>
              <Input id="label-muted" placeholder="Muted" />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="label-required" variant="required" required>
                Required label
              </Label>
              <Input id="label-required" placeholder="Required" />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="label-error" variant="error">
                Error label
              </Label>
              <Input id="label-error" placeholder="Error" error="Invalid value" />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="label-overline" variant="overline" labelSize="sm">
                Overline label
              </Label>
              <Input id="label-overline" placeholder="Overline" />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="label-large" labelSize="lg">
                Large label
              </Label>
              <Input id="label-large" placeholder="Large" />
            </div>
          </CardContent>
        </Card>

        <Card className="mt-8">
          <CardHeader>
            <CardTitle>Textarea</CardTitle>
            <CardDescription>Multiline input with helper and error states.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-8 md:grid-cols-2">
            <Textarea
              label="Description"
              placeholder="Describe your product..."
              hint="Keep it clear and useful for customers."
            />
            <Textarea
              label="With error"
              placeholder="Required description"
              error="This field is required."
            />
          </CardContent>
        </Card>

        <Card className="mt-8">
          <CardHeader>
            <CardTitle>Toast</CardTitle>
            <CardDescription>
              Feedback notifications for success, warning, error, and neutral states.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-4">
            <Button variant="outline" onClick={() => showToast('default')}>
              Default toast
            </Button>
            <Button variant="secondary" onClick={() => showToast('success')}>
              Success toast
            </Button>
            <Button
              variant="outline"
              className="border-amber-500 text-amber-700 hover:bg-amber-50"
              onClick={() => showToast('warning')}
            >
              Warning toast
            </Button>
            <Button variant="danger" onClick={() => showToast('error')}>
              Error toast
            </Button>
          </CardContent>
        </Card>

        <Card className="mt-8">
          <CardHeader>
            <CardTitle>Loader grid</CardTitle>
            <CardDescription>
              Reusable loading indicator with accessible status text and responsive sizes.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap items-center gap-10">
            <div className="grid justify-items-center gap-3">
              <LoaderGrid size="sm" />
              <span className="font-sans text-caption text-neutral-dark">Small</span>
            </div>
            <div className="grid justify-items-center gap-3">
              <LoaderGrid />
              <span className="font-sans text-caption text-neutral-dark">Medium</span>
            </div>
            <div className="grid justify-items-center gap-3">
              <LoaderGrid size="lg" />
              <span className="font-sans text-caption text-neutral-dark">Large</span>
            </div>
          </CardContent>
        </Card>
      </div>
    </main>
  );
}
